"""Disk management (plugin `schijfbeheer`, docs/disk-management.md): Admin → Disk management.

The platform runs in an unprivileged LXC container and cannot see physical disks itself, so
everything about disks goes through the Proxmox host. Phase A (this package) only reads:

- proxmox.py: a small client for the Proxmox VE API (API token, optional certificate pinning)
  and the read-only overview: nodes, disks, ZFS pools, storages and the mount points of the
  containers.

Later phases add writes through the Proxmox API (mount points, new pools) and the ZFS actions
the API does not have through the existing ClusterForge agent.
"""
