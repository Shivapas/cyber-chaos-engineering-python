"""ECR repositories and lifecycle policies - Python port of ``modules/ecr``."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

import pulumi
import pulumi_aws as aws

from .config import DEFAULT_SERVICES, MANAGED_BY

KEEP_LAST_IMAGES = 10

LIFECYCLE_POLICY = json.dumps(
    {
        "rules": [
            {
                "rulePriority": 1,
                "description": f"Keep last {KEEP_LAST_IMAGES} images",
                "selection": {
                    "tagStatus": "any",
                    "countType": "imageCountMoreThan",
                    "countNumber": KEEP_LAST_IMAGES,
                },
                "action": {"type": "expire"},
            }
        ]
    }
)


@dataclass
class EcrArgs:
    environment: str
    """Deployment environment."""

    services: Sequence[str] = DEFAULT_SERVICES
    """Service names to create ECR repos for."""


class Ecr(pulumi.ComponentResource):
    """Outputs: ``ecr_registry_url``, ``repository_urls``."""

    ecr_registry_url: pulumi.Output[str]
    repository_urls: pulumi.Output[dict[str, str]]

    def __init__(
        self,
        name: str,
        args: EcrArgs,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("rampart:infra:Ecr", name, None, opts)
        child = pulumi.ResourceOptions(parent=self)

        # Terraform's toset() de-duplicates and iterates in sorted order.
        services = sorted(set(args.services))

        self.repositories: dict[str, aws.ecr.Repository] = {}
        for service in services:
            repository = aws.ecr.Repository(
                service,
                name=f"rampart/{service}",
                image_tag_mutability="MUTABLE",
                image_scanning_configuration=(
                    aws.ecr.RepositoryImageScanningConfigurationArgs(scan_on_push=True)
                ),
                tags={
                    "Service": service,
                    "Environment": args.environment,
                    "ManagedBy": MANAGED_BY,
                },
                opts=child,
            )
            aws.ecr.LifecyclePolicy(
                service,
                repository=repository.name,
                policy=LIFECYCLE_POLICY,
                opts=child,
            )
            self.repositories[service] = repository

        # outputs.tf
        first = self.repositories[services[0]]
        self.ecr_registry_url = first.repository_url.apply(
            lambda url: url.split("/")[0]
        )
        self.repository_urls = pulumi.Output.all(
            **{svc: repo.repository_url for svc, repo in self.repositories.items()}
        )
        self.register_outputs(
            {
                "ecr_registry_url": self.ecr_registry_url,
                "repository_urls": self.repository_urls,
            }
        )
