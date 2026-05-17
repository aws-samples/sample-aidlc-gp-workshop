#!/usr/bin/env python3
import os

import aws_cdk as cdk

from env_config import resolve_cf_suffix
from stack import GPGameStack, WafStack

app = cdk.App()

account = app.node.try_get_context("account") or os.environ.get("CDK_DEFAULT_ACCOUNT")

# In CI, use direct credential chain instead of CDK bootstrap roles.
synthesizer = cdk.CliCredentialsStackSynthesizer() if os.environ.get("CI") else None

synth_kwargs = {"synthesizer": synthesizer} if synthesizer else {}

# STACK_VARIANT controls which stack to deploy.
# Unset = current default, "v4" = refactored version.
# Both can coexist in the same account with distinct resource names.
stack_variant = os.environ.get("STACK_VARIANT", "")
if stack_variant:
    stack_name = f"GPGame{stack_variant.upper()}Stack"
    prefix = f"gp-game-{stack_variant}"
else:
    stack_name = "GPGameStack"
    prefix = "gp-game"

# Each variant gets its own WAF stack to avoid cross-region export conflicts
waf_stack_name = f"GPGame{stack_variant.upper()}WafStack" if stack_variant else "GPGameWafStack"
waf_stack = WafStack(
    app,
    waf_stack_name,
    env=cdk.Environment(account=account, region="us-east-1"),
    cross_region_references=True,
    **synth_kwargs,
)

cf_suffix = resolve_cf_suffix(app.node.try_get_context)

GPGameStack(
    app,
    stack_name,
    env=cdk.Environment(account=account, region="us-west-2"),
    cross_region_references=True,
    waf_acl_arn=waf_stack.web_acl_arn,
    prefix=prefix,
    cf_suffix=cf_suffix,
    **synth_kwargs,
)

app.synth()
