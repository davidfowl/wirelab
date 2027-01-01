"""Offline tests for the Azure group lease and its two cleanup paths."""
from contextlib import redirect_stdout
from io import StringIO
import os
from unittest import TestCase
from unittest.mock import patch

from . import lifecycle


class Lifecycle(TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.dict(os.environ, GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="2"))
        self.enterContext(patch.object(lifecycle.time, "time", return_value=1800000000))
        self.sleep = self.enterContext(patch.object(lifecycle.time, "sleep"))
        self.enterContext(patch.object(lifecycle, "az", side_effect=self.azure))
        self.group = "/subscriptions/example/resourceGroups/wirelab-testing"
        self.tags = {"wirelabSandbox": "davidfowl/wirelab"}
        self.resources = {}
        self.busy = set()
        self.hide_once = False
        self.deployments = []

    def add(self, kind, name):
        resource = f"{self.group}/providers/{kind}/{name}"
        self.resources[resource] = dict(id=resource, type=kind, name=name)
        return resource

    def azure(self, area, verb, *args, **options):
        if area == "group":
            self.assertEqual(args[args.index("-n") + 1], "wirelab-testing")
            if verb == "show":
                return dict(name="wirelab-testing", id=self.group, tags=self.tags.copy())
            if verb == "update":
                key, value = args[args.index("--set") + 1].split("=", 1)
                self.assertEqual(key, "tags.wirelabLease")
                self.tags["wirelabLease"] = value
                return
        if (area, verb) == ("tag", "update"):
            self.assertEqual(args, ("--resource-id", self.group, "--operation", "Delete",
                                    "--tags", "wirelabLease=" + self.tags["wirelabLease"]))
            self.assertFalse(self.resources, "lease released with resources still present")
            del self.tags["wirelabLease"]
            return
        if (area, verb) == ("deployment", "group"):
            self.assertEqual(args[0], "list")
            self.assertIn("wl-123-2", args[-1])
            return self.deployments
        if (area, verb) == ("resource", "list"):
            self.assertEqual(args[args.index("-g") + 1], "wirelab-testing")
            if self.hide_once:
                self.hide_once = False
                return []
            return list(self.resources.values())
        if (area, verb) == ("resource", "delete"):
            resource = args[args.index("--ids") + 1]
            if self.resources[resource]["type"].lower() == "microsoft.compute/virtualmachines":
                self.assertEqual(args[args.index("--api-version") + 1], "2024-11-01")
            else:
                self.assertNotIn("--api-version", args)
            if resource in self.busy:
                raise RuntimeError("still attached")
            del self.resources[resource]
            return
        self.fail(f"unexpected Azure operation {area} {verb}")

    def test_owner_releases_only_after_removing_all_test_resources(self):
        owner, _ = lifecycle.reserve("load")
        self.assertEqual(owner, "123-2")
        self.add("Microsoft.Storage/storageAccounts", lifecycle.storage(owner))
        self.add("Microsoft.Network/publicIPAddresses", "wl-123-2-ip")
        self.add("Microsoft.Network/natGateways", "wl-123-2-nat")
        self.add("Microsoft.Network/virtualNetworks", "wl-123-2-net")
        for vm in ("wl-123-2-origin", "wl-123-2-driver"):
            self.add("Microsoft.Compute/virtualMachines", vm)
            self.add("Microsoft.Network/networkInterfaces", vm + "-nic")
            self.add("Microsoft.Compute/disks", vm + "-os")
            self.add("Microsoft.DevTestLab/schedules", "shutdown-computevm-" + vm)
        lifecycle.cleanup(expired_only=False)
        self.assertFalse(self.resources)
        self.assertEqual(self.tags, {"wirelabSandbox": "davidfowl/wirelab"})
        lifecycle.cleanup(expired_only=False)  # A repeated cleanup is harmless.

    def test_sweep_recovers_orphan_disk_only_at_expiry(self):
        _, expiry = lifecycle.reserve("verify")
        disk = self.add("Microsoft.Compute/disks", "wl-123-2-origin-os")
        with patch.dict(os.environ, GITHUB_RUN_ID="456"):
            lifecycle.cleanup(expired_only=True, now=expiry - 1)
            self.assertIn(disk, self.resources)
            self.hide_once = True  # A single stale empty list must not release the lease.
            lifecycle.cleanup(expired_only=True, now=expiry)
        self.assertFalse(self.resources)
        self.assertNotIn("wirelabLease", self.tags)

    def test_different_attempt_cannot_take_over_or_clean(self):
        lifecycle.reserve("rollout")
        original = self.tags.copy()
        vm = self.add("Microsoft.Compute/virtualMachines", "wl-123-2-origin")
        with patch.dict(os.environ, GITHUB_RUN_ATTEMPT="3"):
            with self.assertRaises(ValueError):
                lifecycle.reserve("load")
            lifecycle.cleanup(expired_only=False)
        self.assertIn(vm, self.resources)
        self.assertEqual(original, self.tags)

    def test_foreign_resources_remain_and_prevent_release(self):
        lifecycle.reserve("load")
        vm = self.add("Microsoft.Compute/virtualMachines", "wl-456-1-driver")
        wrong_type = self.add("Microsoft.Compute/disks", "wl-123-2-origin")
        with self.assertRaises(RuntimeError):
            lifecycle.cleanup(expired_only=False)
        self.assertEqual(set(self.resources), {vm, wrong_type})
        self.assertIn("wirelabLease", self.tags)

    def test_group_or_resource_identity_disagreement_stops_cleanup(self):
        lifecycle.reserve("load")
        vm = self.add("Microsoft.Compute/virtualMachines", "wl-123-2-origin")
        for tags in ({"wirelabSandbox": "other/project"}, {"wirelabLease": "corrupt"}):
            with self.subTest(tags=tags), patch.dict(self.tags, tags), self.assertRaises(ValueError):
                lifecycle.cleanup(expired_only=True, now=2000000000)
        self.resources[vm]["id"] = vm.replace("wirelab-testing", "other")
        with self.assertRaises(ValueError):
            lifecycle.cleanup(expired_only=False)
        self.assertIn(vm, self.resources)
        self.assertIn("wirelabLease", self.tags)

    def test_canceled_runner_cannot_release_an_active_deployment(self):
        owner, expiry = lifecycle.reserve("load")
        self.deployments = ["Running"]
        with self.assertRaises(RuntimeError):
            lifecycle.cleanup(expired_only=False)
        self.assertIn("wirelabLease", self.tags)
        self.add("Microsoft.Compute/disks", f"wl-{owner}-origin-os")
        self.deployments = ["Failed"]
        lifecycle.cleanup(expired_only=True, now=expiry)
        self.assertFalse(self.resources)
        self.assertNotIn("wirelabLease", self.tags)

    def test_busy_vm_keeps_azure_shutdown(self):
        owner, expiry = lifecycle.reserve("load")
        vm = self.add("Microsoft.Compute/virtualMachines", f"wl-{owner}-origin")
        schedule = self.add("Microsoft.DevTestLab/schedules", f"shutdown-computevm-wl-{owner}-origin")
        self.busy.add(vm)
        with self.assertRaises(RuntimeError):
            lifecycle.cleanup(expired_only=False)
        self.assertIn(schedule, self.resources)
        self.busy.clear()
        lifecycle.cleanup(expired_only=True, now=expiry)
        self.assertFalse(self.resources)

    def test_persistent_failure_retains_lease_for_next_sweep(self):
        _, expiry = lifecycle.reserve("load")
        disk = self.add("Microsoft.Compute/disks", "wl-123-2-origin-os")
        self.busy.add(disk)
        with self.assertRaises(RuntimeError):
            lifecycle.cleanup(expired_only=False)
        self.assertIn("wirelabLease", self.tags)
        self.busy.clear()
        lifecycle.cleanup(expired_only=True, now=expiry + 1)
        self.assertFalse(self.resources)
        self.assertNotIn("wirelabLease", self.tags)

    def test_no_lease_means_no_authority_over_leftovers(self):
        disk = self.add("Microsoft.Compute/disks", "wl-123-2-origin-os")
        with self.assertRaises(ValueError):
            lifecycle.reserve("load")
        with self.assertRaises(ValueError):
            lifecycle.cleanup(expired_only=True)
        self.assertIn(disk, self.resources)
        self.assertNotIn("wirelabLease", self.tags)

    def test_recheck_lease_before_retrying_a_delete(self):
        lifecycle.reserve("load")
        disk = self.add("Microsoft.Compute/disks", "wl-123-2-origin-os")
        self.busy.add(disk)

        def changed(_seconds):
            self.busy.clear()
            self.tags["wirelabLease"] = "456-1-1800008000"

        self.sleep.side_effect = changed
        with self.assertRaises(ValueError):
            lifecycle.cleanup(expired_only=False)
        self.assertIn(disk, self.resources)
        self.assertEqual(self.tags["wirelabLease"], "456-1-1800008000")
