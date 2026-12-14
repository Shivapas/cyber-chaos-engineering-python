"""RAMPART infrastructure as Python (Pulumi).

One module per former Terraform module:

    config.py  <- variables.tf (root)
    vpc.py     <- modules/vpc
    eks.py     <- modules/eks
    ecr.py     <- modules/ecr
    iam.py     <- modules/iam
    stack.py   <- main.tf + outputs.tf (root)
"""

from .config import DEFAULT_SERVICES, StackConfig
from .ecr import Ecr, EcrArgs
from .eks import Eks, EksArgs
from .iam import Iam, IamArgs
from .stack import RampartStack, build_stack
from .vpc import Vpc, VpcArgs

__all__ = [
    "DEFAULT_SERVICES",
    "Ecr",
    "EcrArgs",
    "Eks",
    "EksArgs",
    "Iam",
    "IamArgs",
    "RampartStack",
    "StackConfig",
    "Vpc",
    "VpcArgs",
    "build_stack",
]
