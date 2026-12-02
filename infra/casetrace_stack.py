"""CaseTrace on Amazon ECS Express Mode (Fargate) in the project's Region.

Long-lived, near-free resources are created by deploy.sh outside this stack and only
referenced here, so destroying the stack keeps them:
  - ECR repository  `casetrace`              (the image)
  - Secrets Manager `casetrace/groq-api-key` (the LLM key, never in the image)
"""
from aws_cdk import CfnOutput, RemovalPolicy, Stack
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_iam as iam
from aws_cdk import aws_logs as logs
from aws_cdk import aws_secretsmanager as sm
from constructs import Construct

REPOSITORY = 'casetrace'
SECRET_NAME = 'casetrace/groq-api-key'
NAME = 'casetrace'


class CasetraceStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, image_tag: str, secret_arn: str, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        # Full ARN (with its random suffix) so ECS and IAM match the exact secret.
        secret = sm.Secret.from_secret_complete_arn(self, 'GroqKey', secret_arn)
        image = f'{self.account}.dkr.ecr.{self.region}.amazonaws.com/{REPOSITORY}:{image_tag}'

        # Pulls the image, writes logs, reads the secret at task start.
        execution_role = iam.Role(
            self, 'TaskExecutionRole',
            assumed_by=iam.ServicePrincipal('ecs-tasks.amazonaws.com', conditions={
                'StringEquals': {'aws:SourceAccount': self.account}}),
            managed_policies=[iam.ManagedPolicy.from_aws_managed_policy_name(
                'service-role/AmazonECSTaskExecutionRolePolicy')],
        )
        secret.grant_read(execution_role)

        # Lets ECS create and manage the load balancer, security groups and scaling.
        infrastructure_role = iam.Role(
            self, 'InfrastructureRole',
            assumed_by=iam.ServicePrincipal('ecs.amazonaws.com'),
            managed_policies=[iam.ManagedPolicy.from_aws_managed_policy_name(
                'service-role/AmazonECSInfrastructureRoleforExpressGatewayServices')],
        )

        cluster = ecs.CfnCluster(self, 'Cluster', cluster_name=NAME)

        log_group = logs.LogGroup(
            self, 'Logs', log_group_name=f'/ecs/{NAME}',
            retention=logs.RetentionDays.ONE_MONTH, removal_policy=RemovalPolicy.DESTROY,
        )

        env = {
            'CASETRACE_PUBLIC_DEMO': '1',  # no uploads, no model calls: safe on a public URL
            'CASETRACE_PROVIDER': 'compatible',
            'CASETRACE_BASE_URL': 'https://api.groq.com/openai/v1',
            'CASETRACE_MODEL': 'openai/gpt-oss-120b',
            'CASETRACE_REASONING_EFFORT': 'low',
            'CASETRACE_DATA_DIR': '/tmp/casetrace-data',  # ephemeral, demo data is re-seeded at start
        }

        service = ecs.CfnExpressGatewayService(
            self, 'Service',
            service_name=NAME,
            cluster=cluster.ref,
            execution_role_arn=execution_role.role_arn,
            infrastructure_role_arn=infrastructure_role.role_arn,
            health_check_path='/api/config',
            cpu='1024',
            memory='2048',
            scaling_target=ecs.CfnExpressGatewayService.ExpressGatewayScalingTargetProperty(
                min_task_count=1, max_task_count=1),
            primary_container=ecs.CfnExpressGatewayService.ExpressGatewayContainerProperty(
                image=image,
                container_port=7860,
                aws_logs_configuration=ecs.CfnExpressGatewayService.ExpressGatewayServiceAwsLogsConfigurationProperty(
                    log_group=log_group.log_group_name, log_stream_prefix='ecs'),
                environment=[ecs.CfnExpressGatewayService.KeyValuePairProperty(name=k, value=v)
                             for k, v in env.items()],
                secrets=[ecs.CfnExpressGatewayService.SecretProperty(
                    name='CASETRACE_API_KEY', value_from=secret.secret_arn)],
            ),
        )
        # Roles must exist (with their policies) and the log group must be there before ECS uses them.
        service.node.add_dependency(execution_role, infrastructure_role, log_group)

        CfnOutput(self, 'Endpoint', value=service.attr_endpoint)
        CfnOutput(self, 'ServiceArn', value=service.attr_service_arn)
