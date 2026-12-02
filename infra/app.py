#!/usr/bin/env python3
import os

import aws_cdk as cdk

from casetrace_stack import CasetraceStack

app = cdk.App()
image_tag = app.node.try_get_context('imageTag')
secret_arn = app.node.try_get_context('secretArn')
if not image_tag or not secret_arn:
    raise SystemExit('Run through deploy.sh (it passes -c imageTag=... -c secretArn=...).')

CasetraceStack(
    app, 'CasetraceApp',
    image_tag=image_tag,
    secret_arn=secret_arn,
    env=cdk.Environment(account=os.environ['CDK_DEFAULT_ACCOUNT'], region=os.environ['CDK_DEFAULT_REGION']),
    description='CaseTrace public demo on ECS Express Mode',
)
cdk.Tags.of(app).add('project', 'casetrace')
app.synth()
