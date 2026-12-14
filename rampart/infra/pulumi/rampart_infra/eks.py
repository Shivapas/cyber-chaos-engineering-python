"""EKS cluster and managed node group - Python port of ``modules/eks``."""

from __future__ import annotations

import json
from dataclasses import dataclass

import pulumi
import pulumi_aws as aws

from .config import MANAGED_BY

KUBERNETES_VERSION = "1.30"


def _assume_role_policy(service: str) -> str:
    return json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Action": "sts:AssumeRole",
                    "Effect": "Allow",
                    "Principal": {"Service": service},
                }
            ],
        }
    )


@dataclass
class EksArgs:
    environment: str
    """Deployment environment."""

    vpc_id: pulumi.Input[str]
    """VPC ID for the cluster. Declared but unused, as in the Terraform module."""

    private_subnet_ids: pulumi.Input[list[str]]
    """Private subnet IDs for worker nodes."""

    cluster_name: str = "rampart-cluster"
    """EKS cluster name."""

    node_instance_type: str = "t3.large"
    """EC2 instance type for worker nodes."""

    node_desired_count: int = 2
    """Desired number of worker nodes."""

    node_min_count: int = 2
    """Minimum number of worker nodes."""

    node_max_count: int = 4
    """Maximum number of worker nodes."""


class Eks(pulumi.ComponentResource):
    """Outputs: ``eks_cluster_endpoint``, ``eks_cluster_ca``, ``eks_cluster_name``."""

    eks_cluster_endpoint: pulumi.Output[str]
    eks_cluster_ca: pulumi.Output[str]
    eks_cluster_name: pulumi.Output[str]

    def __init__(
        self,
        name: str,
        args: EksArgs,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("rampart:infra:Eks", name, None, opts)
        child = pulumi.ResourceOptions(parent=self)

        # --- Control plane -------------------------------------------------
        self.cluster_role = aws.iam.Role(
            "cluster",
            name=f"{args.cluster_name}-cluster-role",
            assume_role_policy=_assume_role_policy("eks.amazonaws.com"),
            opts=child,
        )

        cluster_policy = aws.iam.RolePolicyAttachment(
            "cluster-policy",
            policy_arn="arn:aws:iam::aws:policy/AmazonEKSClusterPolicy",
            role=self.cluster_role.name,
            opts=child,
        )

        self.cluster = aws.eks.Cluster(
            "rampart",
            name=args.cluster_name,
            role_arn=self.cluster_role.arn,
            version=KUBERNETES_VERSION,
            vpc_config=aws.eks.ClusterVpcConfigArgs(
                subnet_ids=args.private_subnet_ids,
                endpoint_private_access=True,
                endpoint_public_access=False,
            ),
            tags={
                "Name": args.cluster_name,
                "Environment": args.environment,
                "ManagedBy": MANAGED_BY,
            },
            opts=pulumi.ResourceOptions(parent=self, depends_on=[cluster_policy]),
        )

        # --- Worker nodes --------------------------------------------------
        self.node_role = aws.iam.Role(
            "node-group",
            name=f"{args.cluster_name}-node-role",
            assume_role_policy=_assume_role_policy("ec2.amazonaws.com"),
            opts=child,
        )

        node_policies = [
            aws.iam.RolePolicyAttachment(
                logical_name,
                policy_arn=f"arn:aws:iam::aws:policy/{policy}",
                role=self.node_role.name,
                opts=child,
            )
            for logical_name, policy in (
                ("node-worker", "AmazonEKSWorkerNodePolicy"),
                ("node-cni", "AmazonEKS_CNI_Policy"),
                ("node-ecr", "AmazonEC2ContainerRegistryReadOnly"),
            )
        ]

        self.node_group = aws.eks.NodeGroup(
            "rampart",
            cluster_name=self.cluster.name,
            node_group_name="rampart-workers",
            node_role_arn=self.node_role.arn,
            subnet_ids=args.private_subnet_ids,
            instance_types=[args.node_instance_type],
            scaling_config=aws.eks.NodeGroupScalingConfigArgs(
                desired_size=args.node_desired_count,
                min_size=args.node_min_count,
                max_size=args.node_max_count,
            ),
            tags={
                "Name": f"{args.cluster_name}-workers",
                "Environment": args.environment,
            },
            opts=pulumi.ResourceOptions(parent=self, depends_on=node_policies),
        )

        # outputs.tf
        self.eks_cluster_endpoint = self.cluster.endpoint
        self.eks_cluster_ca = pulumi.Output.secret(
            self.cluster.certificate_authority.data
        )
        self.eks_cluster_name = self.cluster.name
        self.register_outputs(
            {
                "eks_cluster_endpoint": self.eks_cluster_endpoint,
                "eks_cluster_ca": self.eks_cluster_ca,
                "eks_cluster_name": self.eks_cluster_name,
            }
        )
