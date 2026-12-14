"""Offline tests: run the program against Pulumi mocks (no AWS access needed)."""

from __future__ import annotations

import json
from collections import Counter

import pulumi

RESOURCES: list[pulumi.runtime.MockResourceArgs] = []
ISSUER = "https://oidc.eks.ap-south-1.amazonaws.com/id/EXAMPLE"


class Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args: pulumi.runtime.MockResourceArgs):
        RESOURCES.append(args)
        state = dict(args.inputs)
        physical = args.inputs.get("name", args.name)
        state.setdefault("name", physical)
        state["arn"] = f"arn:aws:mock:::{physical}"
        if args.typ == "aws:ecr/repository:Repository":
            state["repositoryUrl"] = (
                f"123456789012.dkr.ecr.ap-south-1.amazonaws.com/{physical}"
            )
        if args.typ == "aws:eks/cluster:Cluster":
            state["endpoint"] = "https://eks.mock"
            state["certificateAuthority"] = {"data": "Q0E="}
        return [f"{args.name}-id", state]

    def call(self, args: pulumi.runtime.MockCallArgs):
        if args.token == "aws:index/getAvailabilityZones:getAvailabilityZones":
            return {"names": ["ap-south-1a", "ap-south-1b", "ap-south-1c"]}
        if args.token == "aws:eks/getCluster:getCluster":
            return {"identities": [{"oidcs": [{"issuer": ISSUER}]}]}
        return {}


pulumi.runtime.set_mocks(Mocks(), project="rampart-infra", stack="test")

from rampart_infra import StackConfig, build_stack
from rampart_infra.vpc import cidrsubnet

STACK = build_stack(
    StackConfig(
        aws_account_id="123456789012",
        vault_addr="https://vault.test:8200",
    )
)


def _of_type(typ: str) -> dict[str, dict]:
    return {r.name: r.inputs for r in RESOURCES if r.typ == typ}


def test_cidrsubnet_matches_terraform():
    assert cidrsubnet("10.0.0.0/16", 4, 0) == "10.0.0.0/20"
    assert cidrsubnet("10.0.0.0/16", 4, 1) == "10.0.16.0/20"
    assert cidrsubnet("10.0.0.0/16", 4, 2) == "10.0.32.0/20"
    assert cidrsubnet("10.0.0.0/16", 4, 3) == "10.0.48.0/20"


@pulumi.runtime.test
def test_resource_inventory():
    def check(_):
        counts = Counter(r.typ for r in RESOURCES if r.typ.startswith("aws:"))
        assert counts == {
            "aws:ec2/vpc:Vpc": 1,
            "aws:ec2/subnet:Subnet": 4,
            "aws:ec2/internetGateway:InternetGateway": 1,
            "aws:ec2/eip:Eip": 1,
            "aws:ec2/natGateway:NatGateway": 1,
            "aws:ec2/routeTable:RouteTable": 2,
            "aws:ec2/routeTableAssociation:RouteTableAssociation": 4,
            "aws:eks/cluster:Cluster": 1,
            "aws:eks/nodeGroup:NodeGroup": 1,
            "aws:ecr/repository:Repository": 6,
            "aws:ecr/lifecyclePolicy:LifecyclePolicy": 6,
            "aws:iam/role:Role": 9,
            "aws:iam/policy:Policy": 1,
            "aws:iam/rolePolicyAttachment:RolePolicyAttachment": 5,
        }

    return STACK.iam.scheduler_policy_attachment.id.apply(check)


@pulumi.runtime.test
def test_subnets():
    def check(_):
        subnets = _of_type("aws:ec2/subnet:Subnet")
        assert subnets["private-0"]["cidrBlock"] == "10.0.0.0/20"
        assert subnets["private-1"]["cidrBlock"] == "10.0.16.0/20"
        assert subnets["public-0"]["cidrBlock"] == "10.0.32.0/20"
        assert subnets["public-1"]["cidrBlock"] == "10.0.48.0/20"
        assert subnets["private-1"]["availabilityZone"] == "ap-south-1b"
        assert subnets["public-0"]["mapPublicIpOnLaunch"] is True
        assert "mapPublicIpOnLaunch" not in subnets["private-0"]
        assert subnets["private-0"]["tags"]["kubernetes.io/role/internal-elb"] == "1"
        assert subnets["public-0"]["tags"]["kubernetes.io/role/elb"] == "1"

    return STACK.vpc.private_subnet_ids.apply(check)


@pulumi.runtime.test
def test_cluster_is_private_and_sized():
    def check(_):
        cluster = _of_type("aws:eks/cluster:Cluster")["rampart"]
        assert cluster["name"] == "rampart-cluster"
        assert cluster["version"] == "1.30"
        assert cluster["vpcConfig"]["endpointPrivateAccess"] is True
        assert cluster["vpcConfig"]["endpointPublicAccess"] is False
        assert cluster["vpcConfig"]["subnetIds"] == ["private-0-id", "private-1-id"]

        nodes = _of_type("aws:eks/nodeGroup:NodeGroup")["rampart"]
        assert nodes["nodeGroupName"] == "rampart-workers"
        assert nodes["instanceTypes"] == ["t3.large"]
        assert nodes["scalingConfig"] == {
            "desiredSize": 2,
            "minSize": 2,
            "maxSize": 4,
        }

    return STACK.eks.eks_cluster_name.apply(check)


@pulumi.runtime.test
def test_ecr_repositories():
    def check(urls):
        repos = _of_type("aws:ecr/repository:Repository")
        assert sorted(r["name"] for r in repos.values()) == [
            "rampart/control-plane",
            "rampart/credential-proxy",
            "rampart/discovery",
            "rampart/evidence-ledger",
            "rampart/executor",
            "rampart/judge",
        ]
        for repo in repos.values():
            assert repo["imageTagMutability"] == "MUTABLE"
            assert repo["imageScanningConfiguration"]["scanOnPush"] is True
        policy = json.loads(
            _of_type("aws:ecr/lifecyclePolicy:LifecyclePolicy")["judge"]["policy"]
        )
        assert policy["rules"][0]["selection"]["countNumber"] == 10
        assert urls["judge"].endswith("/rampart/judge")

    return STACK.ecr.repository_urls.apply(check)


@pulumi.runtime.test
def test_registry_url_output():
    return STACK.ecr.ecr_registry_url.apply(
        lambda url: _assert_eq(url, "123456789012.dkr.ecr.ap-south-1.amazonaws.com")
    )


@pulumi.runtime.test
def test_irsa_roles():
    def check(arns):
        roles = _of_type("aws:iam/role:Role")
        assert set(arns) == {
            "executor",
            "judge",
            "control-plane",
            "discovery",
            "credential-proxy",
            "evidence-ledger",
        }
        judge = roles["service-account-judge"]
        assert judge["name"] == "rampart-judge-sa-staging"
        statement = json.loads(judge["assumeRolePolicy"])["Statement"][0]
        assert statement["Action"] == "sts:AssumeRoleWithWebIdentity"
        assert statement["Principal"] == {"Federated": ISSUER}
        assert statement["Condition"]["StringEquals"] == {
            "oidc.eks.ap-south-1.amazonaws.com/id/EXAMPLE:sub": (
                "system:serviceaccount:rampart-system:rampart-judge"
            )
        }
        scheduler = json.loads(roles["scheduler"]["assumeRolePolicy"])
        assert list(
            scheduler["Statement"][0]["Condition"]["StringEquals"].values()
        ) == ["system:serviceaccount:rampart-system:rampart-scheduler"]

        policy = _of_type("aws:iam/policy:Policy")["scheduler-k8s"]
        assert json.loads(policy["policy"])["Statement"][0]["Resource"] == (
            "arn:aws:eks:ap-south-1:123456789012:cluster/rampart-cluster"
        )

    return STACK.iam.service_account_role_arns.apply(check)


@pulumi.runtime.test
def test_cluster_ca_is_secret():
    async def check(_):
        assert await STACK.eks.eks_cluster_ca.is_secret() is True
        assert await STACK.eks.eks_cluster_endpoint.is_secret() is False

    return STACK.eks.eks_cluster_name.apply(check)


def _assert_eq(actual, expected):
    assert actual == expected
