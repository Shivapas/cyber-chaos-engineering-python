"""IRSA roles for service accounts - Python port of ``modules/iam``."""

from __future__ import annotations

import json
from dataclasses import dataclass

import pulumi
import pulumi_aws as aws

from .config import DEFAULT_SERVICES, MANAGED_BY

K8S_NAMESPACE = "rampart-system"

# Hard-coded in the Terraform policy ARN (not taken from var.aws_region).
CLUSTER_ARN_REGION = "ap-south-1"


def _irsa_trust_policy(
    oidc_provider_arn: pulumi.Input[str],
    oidc_provider_url: pulumi.Input[str],
    service_account: str,
) -> pulumi.Output[str]:
    """Trust policy letting one K8s service account assume a role via OIDC."""
    return pulumi.Output.all(oidc_provider_arn, oidc_provider_url).apply(
        lambda v: json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {"Federated": v[0]},
                        "Action": "sts:AssumeRoleWithWebIdentity",
                        "Condition": {
                            "StringEquals": {
                                f"{v[1]}:sub": (
                                    f"system:serviceaccount:{K8S_NAMESPACE}:"
                                    f"{service_account}"
                                )
                            }
                        },
                    }
                ],
            }
        )
    )


@dataclass
class IamArgs:
    cluster_name: pulumi.Input[str]
    """EKS cluster name."""

    environment: str
    """Deployment environment."""

    aws_account_id: str
    """AWS account ID."""

    oidc_provider_arn: pulumi.Input[str]
    """EKS OIDC provider ARN for IRSA."""

    oidc_provider_url: pulumi.Input[str]
    """EKS OIDC provider URL for IRSA."""


class Iam(pulumi.ComponentResource):
    """Outputs: ``service_account_role_arns``, ``scheduler_role_arn``."""

    service_account_role_arns: pulumi.Output[dict[str, str]]
    scheduler_role_arn: pulumi.Output[str]

    def __init__(
        self,
        name: str,
        args: IamArgs,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("rampart:infra:Iam", name, None, opts)
        child = pulumi.ResourceOptions(parent=self)
        env = args.environment

        self.service_account_roles: dict[str, aws.iam.Role] = {
            service: aws.iam.Role(
                f"service-account-{service}",
                name=f"rampart-{service}-sa-{env}",
                assume_role_policy=_irsa_trust_policy(
                    args.oidc_provider_arn,
                    args.oidc_provider_url,
                    f"rampart-{service}",
                ),
                tags={
                    "Service": service,
                    "Environment": env,
                    "ManagedBy": MANAGED_BY,
                },
                opts=child,
            )
            for service in sorted(DEFAULT_SERVICES)
        }

        self.scheduler_role = aws.iam.Role(
            "scheduler",
            name=f"rampart-scheduler-{env}",
            assume_role_policy=_irsa_trust_policy(
                args.oidc_provider_arn,
                args.oidc_provider_url,
                "rampart-scheduler",
            ),
            opts=child,
        )

        self.scheduler_policy = aws.iam.Policy(
            "scheduler-k8s",
            name=f"rampart-scheduler-k8s-{env}",
            description="Allows Scheduler to manage EKS Jobs",
            policy=pulumi.Output.from_input(args.cluster_name).apply(
                lambda cluster_name: json.dumps(
                    {
                        "Version": "2012-10-17",
                        "Statement": [
                            {
                                "Effect": "Allow",
                                "Action": ["eks:DescribeCluster"],
                                "Resource": (
                                    f"arn:aws:eks:{CLUSTER_ARN_REGION}:"
                                    f"{args.aws_account_id}:cluster/{cluster_name}"
                                ),
                            }
                        ],
                    }
                )
            ),
            opts=child,
        )

        self.scheduler_policy_attachment = aws.iam.RolePolicyAttachment(
            "scheduler-k8s",
            policy_arn=self.scheduler_policy.arn,
            role=self.scheduler_role.name,
            opts=child,
        )

        # outputs.tf
        self.service_account_role_arns = pulumi.Output.all(
            **{svc: role.arn for svc, role in self.service_account_roles.items()}
        )
        self.scheduler_role_arn = self.scheduler_role.arn
        self.register_outputs(
            {
                "service_account_role_arns": self.service_account_role_arns,
                "scheduler_role_arn": self.scheduler_role_arn,
            }
        )
