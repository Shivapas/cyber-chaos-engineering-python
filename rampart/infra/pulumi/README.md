# RAMPART infrastructure (Pulumi, Python)

Python port of the former `infra/terraform` HCL. It provisions the same AWS
resources: VPC and networking, the EKS cluster and node group, one ECR
repository per service, and the IRSA IAM roles.

## Layout

| Terraform (HCL)                    | Python                      |
| ---------------------------------- | --------------------------- |
| `variables.tf`                     | `rampart_infra/config.py`   |
| `main.tf`, `outputs.tf`            | `rampart_infra/stack.py`    |
| `modules/vpc`                      | `rampart_infra/vpc.py`      |
| `modules/eks`                      | `rampart_infra/eks.py`      |
| `modules/ecr`                      | `rampart_infra/ecr.py`      |
| `modules/iam`                      | `rampart_infra/iam.py`      |
| `terraform { backend "s3" }`       | `Pulumi.yaml` (`backend`)   |
| `*.tfvars`                         | `Pulumi.<stack>.yaml`       |

Each module is a `pulumi.ComponentResource` with a typed `...Args` dataclass
(the module's variables and defaults) and attributes named after the old
module outputs.

## Usage

```bash
cd rampart/infra/pulumi
python -m venv venv && venv/bin/pip install -r requirements.txt
pulumi stack select staging --create
pulumi config set aws_account_id <account-id>
pulumi config set vault_addr <vault-address>
pulumi preview
pulumi up
```

Stack outputs: `eks_cluster_endpoint`, `eks_cluster_ca` (secret),
`ecr_registry_url`, `vault_addr`, `evidence_db_endpoint`.

## Tests

The tests run the whole program against Pulumi mocks, so they need no AWS
credentials:

```bash
pip install -r requirements-dev.txt
pytest tests -q
```

## Moving an existing deployment

If the Terraform code was already applied, Pulumi does not know about those
resources and `pulumi up` would try to create duplicates. Adopt them first
with `pulumi import` (or `pulumi convert --from terraform` with the state
file) and confirm `pulumi preview` shows no replacements.

## Differences from the Terraform code

- The `ManagedBy` tag is `pulumi` instead of `terraform`
  (`MANAGED_BY` in `config.py`).
- Everything else is carried over as-is, including the points marked with
  comments in the code: the OIDC issuer URL is passed where an OIDC provider
  ARN is expected, and the scheduler policy hard-codes `ap-south-1`.
