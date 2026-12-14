"""VPC, subnets, gateways and routing - Python port of ``modules/vpc``."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass

import pulumi
import pulumi_aws as aws

from .config import MANAGED_BY

SUBNETS_PER_TIER = 2


def cidrsubnet(prefix: str, newbits: int, netnum: int) -> str:
    """Python equivalent of Terraform's ``cidrsubnet()``."""
    network = ipaddress.ip_network(prefix)
    return str(list(network.subnets(prefixlen_diff=newbits))[netnum])


@dataclass
class VpcArgs:
    environment: str
    """Deployment environment (staging, prod-poc)."""

    vpc_cidr: str = "10.0.0.0/16"
    """CIDR block for the VPC."""

    region: str = "ap-south-1"
    """AWS region. Declared but unused, exactly as in the Terraform module."""


class Vpc(pulumi.ComponentResource):
    """Outputs: ``vpc_id``, ``private_subnet_ids``, ``public_subnet_ids``."""

    vpc_id: pulumi.Output[str]
    private_subnet_ids: pulumi.Output[list[str]]
    public_subnet_ids: pulumi.Output[list[str]]

    def __init__(
        self,
        name: str,
        args: VpcArgs,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("rampart:infra:Vpc", name, None, opts)
        child = pulumi.ResourceOptions(parent=self)
        env = args.environment

        # data "aws_availability_zones" "available"
        zones = aws.get_availability_zones_output(
            state="available", opts=pulumi.InvokeOptions(parent=self)
        )

        self.vpc = aws.ec2.Vpc(
            "rampart",
            cidr_block=args.vpc_cidr,
            enable_dns_support=True,
            enable_dns_hostnames=True,
            tags={
                "Name": f"rampart-vpc-{env}",
                "Environment": env,
                "ManagedBy": MANAGED_BY,
            },
            opts=child,
        )

        self.private_subnets = [
            aws.ec2.Subnet(
                f"private-{i}",
                vpc_id=self.vpc.id,
                cidr_block=cidrsubnet(args.vpc_cidr, 4, i),
                availability_zone=zones.names[i],
                tags={
                    "Name": f"rampart-private-{i}-{env}",
                    "kubernetes.io/role/internal-elb": "1",
                    "Environment": env,
                },
                opts=child,
            )
            for i in range(SUBNETS_PER_TIER)
        ]

        self.public_subnets = [
            aws.ec2.Subnet(
                f"public-{i}",
                vpc_id=self.vpc.id,
                cidr_block=cidrsubnet(args.vpc_cidr, 4, i + 2),
                availability_zone=zones.names[i],
                map_public_ip_on_launch=True,
                tags={
                    "Name": f"rampart-public-{i}-{env}",
                    "kubernetes.io/role/elb": "1",
                    "Environment": env,
                },
                opts=child,
            )
            for i in range(SUBNETS_PER_TIER)
        ]

        self.internet_gateway = aws.ec2.InternetGateway(
            "rampart",
            vpc_id=self.vpc.id,
            tags={"Name": f"rampart-igw-{env}", "Environment": env},
            opts=child,
        )

        self.nat_eip = aws.ec2.Eip("nat-0", domain="vpc", opts=child)

        self.nat_gateway = aws.ec2.NatGateway(
            "rampart",
            allocation_id=self.nat_eip.id,
            subnet_id=self.public_subnets[0].id,
            tags={"Name": f"rampart-nat-{env}", "Environment": env},
            opts=pulumi.ResourceOptions(
                parent=self, depends_on=[self.internet_gateway]
            ),
        )

        self.private_route_table = aws.ec2.RouteTable(
            "private",
            vpc_id=self.vpc.id,
            routes=[
                aws.ec2.RouteTableRouteArgs(
                    cidr_block="0.0.0.0/0",
                    nat_gateway_id=self.nat_gateway.id,
                )
            ],
            tags={"Name": f"rampart-private-rt-{env}", "Environment": env},
            opts=child,
        )

        self.public_route_table = aws.ec2.RouteTable(
            "public",
            vpc_id=self.vpc.id,
            routes=[
                aws.ec2.RouteTableRouteArgs(
                    cidr_block="0.0.0.0/0",
                    gateway_id=self.internet_gateway.id,
                )
            ],
            tags={"Name": f"rampart-public-rt-{env}", "Environment": env},
            opts=child,
        )

        for i, subnet in enumerate(self.private_subnets):
            aws.ec2.RouteTableAssociation(
                f"private-{i}",
                subnet_id=subnet.id,
                route_table_id=self.private_route_table.id,
                opts=child,
            )

        for i, subnet in enumerate(self.public_subnets):
            aws.ec2.RouteTableAssociation(
                f"public-{i}",
                subnet_id=subnet.id,
                route_table_id=self.public_route_table.id,
                opts=child,
            )

        # outputs.tf
        self.vpc_id = self.vpc.id
        self.private_subnet_ids = pulumi.Output.all(
            *[s.id for s in self.private_subnets]
        )
        self.public_subnet_ids = pulumi.Output.all(*[s.id for s in self.public_subnets])
        self.register_outputs(
            {
                "vpc_id": self.vpc_id,
                "private_subnet_ids": self.private_subnet_ids,
                "public_subnet_ids": self.public_subnet_ids,
            }
        )
