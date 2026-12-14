"""Root composition - Python port of the root ``main.tf`` and ``outputs.tf``."""

from __future__ import annotations

from dataclasses import dataclass

import pulumi
import pulumi_aws as aws

from .config import StackConfig
from .ecr import Ecr, EcrArgs
from .eks import Eks, EksArgs
from .iam import Iam, IamArgs
from .vpc import Vpc, VpcArgs


@dataclass
class RampartStack:
    provider: aws.Provider
    vpc: Vpc
    eks: Eks
    ecr: Ecr
    iam: Iam


def build_stack(config: StackConfig) -> RampartStack:
    """Create every resource and export the stack outputs."""

    # provider "aws" { region = var.aws_region }
    provider = aws.Provider("aws", region=config.aws_region)
    opts = pulumi.ResourceOptions(providers=[provider])

    vpc = Vpc("vpc", VpcArgs(environment=config.environment), opts=opts)

    eks = Eks(
        "eks",
        EksArgs(
            environment=config.environment,
            vpc_id=vpc.vpc_id,
            private_subnet_ids=vpc.private_subnet_ids,
        ),
        opts=opts,
    )

    ecr = Ecr("ecr", EcrArgs(environment=config.environment), opts=opts)

    # data "aws_eks_cluster" "rampart"
    cluster = aws.eks.get_cluster_output(
        name=eks.eks_cluster_name,
        opts=pulumi.InvokeOptions(provider=provider),
    )
    oidc_issuer = cluster.identities[0].oidcs[0].issuer

    # NOTE: carried over unchanged from main.tf - the issuer URL is passed as
    # `oidc_provider_arn`. A working IRSA trust policy needs the ARN of an
    # aws.iam.OpenIdConnectProvider, which neither codebase creates yet.
    iam = Iam(
        "iam",
        IamArgs(
            cluster_name=eks.eks_cluster_name,
            environment=config.environment,
            aws_account_id=config.aws_account_id,
            oidc_provider_arn=oidc_issuer,
            oidc_provider_url=oidc_issuer.apply(
                lambda url: url.replace("https://", "")
            ),
        ),
        opts=opts,
    )

    # outputs.tf
    pulumi.export("eks_cluster_endpoint", eks.eks_cluster_endpoint)
    pulumi.export("eks_cluster_ca", eks.eks_cluster_ca)  # secret
    pulumi.export("ecr_registry_url", ecr.ecr_registry_url)
    pulumi.export("vault_addr", config.vault_addr)
    pulumi.export("evidence_db_endpoint", config.evidence_db_endpoint)

    return RampartStack(provider=provider, vpc=vpc, eks=eks, ecr=ecr, iam=iam)
