"""Pulumi entry point: `pulumi up` runs this file."""

from rampart_infra import StackConfig, build_stack

build_stack(StackConfig.from_pulumi())
