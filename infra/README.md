# CaseTrace on AWS (ECS Express Mode)

Public demo of CaseTrace (`CASETRACE_PUBLIC_DEMO=1`: no uploads, no model calls) on Amazon ECS
Express Mode (Fargate), in the Region set in your AWS CLI config (`eu-north-1` for this project).

## What gets created

| Resource | Where | Removed by `destroy.sh` |
|---|---|---|
| ECS Express service `casetrace` (1 Fargate task, 1 vCPU / 2 GB, HTTPS load balancer managed by ECS) | stack `CasetraceApp` | yes |
| ECS cluster `casetrace` | stack | yes |
| Task execution role (pull image, write logs, read the Groq secret only) | stack | yes |
| Infrastructure role (lets ECS manage the load balancer, security groups, scaling) | stack | yes |
| Log group `/ecs/casetrace` (30 days) | stack | yes |
| ECR repository `casetrace` (last 3 images kept) | `deploy.sh` | only with `--all` |
| Secrets Manager secret `casetrace/groq-api-key` (from `CASETRACE_API_KEY` in `../.env`) | `deploy.sh` | only with `--all` |
| CDK bootstrap stack `CDKToolkit` | `cdk bootstrap` | no |

Cost while deployed: about 50–60 USD/month (Fargate task + load balancer).
After `destroy.sh`: well under 1 USD/month (secret 0.40 USD, image storage a few cents).

## Usage

Prerequisites: AWS CLI logged in (`aws login`), Docker running, Node.js, Python 3.

```bash
bash infra/deploy.sh          # build + push image, deploy stack, wait for the URL to answer
bash infra/destroy.sh         # delete everything that costs money
bash infra/destroy.sh --all   # also delete the ECR repository and the secret
```

`deploy.sh` is also the update command: it pushes a new image tag and redeploys.

The secret is created once from `.env`. To change the key later:
`aws secretsmanager put-secret-value --secret-id casetrace/groq-api-key --secret-string <key>`,
then run `deploy.sh` again.

## Files

- `app.py`, `casetrace_stack.py`: the CDK app (Python, `aws-cdk-lib` pinned in `requirements.txt`).
- `common.sh`: shared settings, Python venv, pinned CDK CLI fetched over HTTPS.
- `deploy.sh`, `destroy.sh`: the two entry points.

`destroy.sh` also removes same-named resources created by hand before this stack existed
(first deployment was done with the CLI); it is a no-op once everything is managed by the stack.
