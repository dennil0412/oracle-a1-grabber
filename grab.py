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
    return oci.core.ComputeClient(config), config["tenancy"]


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


def launch(compute, compartment_id):
    details = LaunchInstanceDetails(
        compartment_id=compartment_id,
        availability_domain=required("OCI_AVAILABILITY_DOMAIN"),
        display_name="oracle-a1-free",
        shape="VM.Standard.A1.Flex",
        shape_config=LaunchInstanceShapeConfigDetails(ocpus=2, memory_in_gbs=12),
        source_details=InstanceSourceViaImageDetails(
            source_type="image",
            image_id=required("OCI_IMAGE_OCID"),
            boot_volume_size_in_gbs=100,
        ),
        create_vnic_details=CreateVnicDetails(
            subnet_id=required("OCI_SUBNET_OCID"),
            assign_public_ip=True,
        ),
        metadata={"ssh_authorized_keys": required("SSH_PUBLIC_KEY")},
        freeform_tags={"managed-by": "github-actions-grabber"},
    )
    return compute.launch_instance(details).data


def main():
    compute, tenancy = build_client()
    compartment_id = os.environ.get("OCI_COMPARTMENT_OCID", "").strip() or tenancy

    found = existing_a1(compute, compartment_id)
    if found:
        print(f"An A1 instance already exists ({found.lifecycle_state}); nothing to do.")
        return 0

    if DRY_RUN:
        print("Dry run OK: credentials work, no A1 instance exists, no launch attempted.")
        return 0

    deadline = time.monotonic() + LOOP_MINUTES * 60
    attempt = 0
    while time.monotonic() < deadline:
        attempt += 1
        try:
            instance = launch(compute, compartment_id)
            print(f"SUCCESS on attempt {attempt}: instance is {instance.lifecycle_state}.")
            print("Check the Oracle console for the public IP. Stopping.")
            with open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a") as fh:
                fh.write("grabbed=true\n")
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
                wait = random.randint(75, 105)
                print(f"Attempt {attempt}: no capacity yet, retry in {wait}s.", flush=True)
            else:
                wait = random.randint(75, 105)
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
