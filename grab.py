#!/usr/bin/env python3
"""Try to launch one Oracle Cloud Always Free Ampere A1 instance.

Configuration comes only from environment variables (GitHub Actions secrets).
No account identifiers or keys are stored in this repository.
"""

import os
import random
import sys
import time

import oci
from oci.core.models import (
    CreateVnicDetails,
    InstanceSourceViaImageDetails,
    LaunchInstanceDetails,
    LaunchInstanceShapeConfigDetails,
)
from oci.exceptions import ServiceError

LOOP_MINUTES = int(os.environ.get("LOOP_MINUTES", "55"))
DRY_RUN = os.environ.get("DRY_RUN", "") == "1"


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"Missing required secret: {name}", flush=True)
        sys.exit(2)
    return value


def build_client():
    config = {
        "user": required("OCI_USER_OCID"),
        "fingerprint": required("OCI_FINGERPRINT"),
        "tenancy": required("OCI_TENANCY_OCID"),
        "region": os.environ.get("OCI_REGION", "us-sanjose-1"),
        "key_content": required("OCI_PRIVATE_KEY"),
    }
    return oci.core.ComputeClient(config), config


def existing_a1(compute, compartment_id):
    instances = oci.pagination.list_call_get_all_results(
        compute.list_instances, compartment_id=compartment_id
    ).data
    for instance in instances:
        if instance.shape == "VM.Standard.A1.Flex" and instance.lifecycle_state not in (
            "TERMINATED",
            "TERMINATING",
        ):
            return instance
    return None


def discover(config, compute, compartment_id):
    """Resolve AD, public subnet and latest Ubuntu 24.04 ARM image.

    Each value can be pinned through an environment variable; when the
    variable is empty the script looks it up through the OCI API, so the
    user only has to provide credentials as secrets.
    """
    ad = os.environ.get("OCI_AVAILABILITY_DOMAIN", "").strip()
    if not ad:
        identity = oci.identity.IdentityClient(config)
        domains = identity.list_availability_domains(compartment_id).data
        ad = domains[0].name

    subnet_id = os.environ.get("OCI_SUBNET_OCID", "").strip()
    if not subnet_id:
        network = oci.core.VirtualNetworkClient(config)
        subnets = oci.pagination.list_call_get_all_results(
            network.list_subnets, compartment_id=compartment_id
        ).data
        public = [
            s
            for s in subnets
            if not s.prohibit_public_ip_on_vnic and s.lifecycle_state == "AVAILABLE"
        ]
        if not public:
            print("No public subnet found in the compartment.", flush=True)
            sys.exit(2)
        subnet_id = public[0].id

    image_id = os.environ.get("OCI_IMAGE_OCID", "").strip()
    if not image_id:
        images = oci.pagination.list_call_get_all_results(
            compute.list_images,
            compartment_id=compartment_id,
            operating_system="Canonical Ubuntu",
            operating_system_version="24.04",
            shape="VM.Standard.A1.Flex",
            sort_by="TIMECREATED",
            sort_order="DESC",
        ).data
        arm = [i for i in images if "aarch64" in (i.display_name or "")]
        if not arm:
            print("No Ubuntu 24.04 ARM image found.", flush=True)
            sys.exit(2)
        image_id = arm[0].id
        print(f"Using image {arm[0].display_name}.", flush=True)

    return ad, subnet_id, image_id


def launch(compute, compartment_id, ad, subnet_id, image_id):
    details = LaunchInstanceDetails(
        compartment_id=compartment_id,
        availability_domain=ad,
        display_name="oracle-a1-free",
        shape="VM.Standard.A1.Flex",
        shape_config=LaunchInstanceShapeConfigDetails(ocpus=2, memory_in_gbs=12),
        source_details=InstanceSourceViaImageDetails(
            source_type="image",
            image_id=image_id,
            boot_volume_size_in_gbs=100,
        ),
        create_vnic_details=CreateVnicDetails(
            subnet_id=subnet_id,
            assign_public_ip=True,
        ),
        metadata={"ssh_authorized_keys": required("SSH_PUBLIC_KEY")},
        freeform_tags={"managed-by": "github-actions-grabber"},
    )
    return compute.launch_instance(details).data


def main():
    compute, config = build_client()
    compartment_id = os.environ.get("OCI_COMPARTMENT_OCID", "").strip() or config["tenancy"]

    # Startup queries can hit transient network/API errors; retry a few
    # times before giving up on this hourly run.
    for startup_try in range(1, 4):
        try:
            found = existing_a1(compute, compartment_id)
            if found:
                print(f"An A1 instance already exists ({found.lifecycle_state}); nothing to do.")
                return 0
            ad, subnet_id, image_id = discover(config, compute, compartment_id)
            break
        except ServiceError as err:
            if err.status in (401, 403):
                print(f"Fatal startup error {err.status} {err.code}: {err.message}")
                return 2
            print(f"Startup try {startup_try} failed ({err.status} {err.code}); retrying in 60s.", flush=True)
            if startup_try == 3:
                return 2
            time.sleep(60)

    if DRY_RUN:
        print(
            "Dry run OK: credentials work, AD/subnet/image resolved, "
            "no A1 instance exists, no launch attempted."
        )
        return 0

    deadline = time.monotonic() + LOOP_MINUTES * 60
    attempt = 0
    while time.monotonic() < deadline:
        attempt += 1
        try:
            instance = launch(compute, compartment_id, ad, subnet_id, image_id)
            print(f"SUCCESS on attempt {attempt}: instance is {instance.lifecycle_state}.")
            print("Check the Oracle console for the public IP. Stopping.")
            with open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a") as fh:
                fh.write("grabbed=true\n")
                fh.write(f"instance_id={instance.id}\n")
            return 0
        except ServiceError as err:
            message = (err.message or "").lower()
            code = (err.code or "").lower()
            if err.status == 429 or "toomanyrequests" in code:
                wait = random.randint(300, 600)
                print(f"Attempt {attempt}: rate limited (429), cooling down {wait}s.", flush=True)
            elif err.status in (401, 403) or "limitexceeded" in code or "notauthorized" in code:
                print(f"Attempt {attempt}: fatal error {err.status} {err.code}: {err.message}")
                return 2
            elif "capacity" in message or err.status >= 500:
                wait = random.randint(105, 135)
                print(f"Attempt {attempt}: no capacity yet, retry in {wait}s.", flush=True)
            else:
                wait = random.randint(105, 135)
                print(
                    f"Attempt {attempt}: error {err.status} {err.code}: {err.message}; retry in {wait}s.",
                    flush=True,
                )
            if time.monotonic() + wait >= deadline:
                break
            time.sleep(wait)

    print(f"Loop finished after {attempt} attempts without capacity. Next hourly run will retry.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
