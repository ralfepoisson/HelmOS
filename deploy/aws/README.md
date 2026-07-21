# HelmOS consolidation AWS boundary

This directory describes the AWS resources that remain necessary after HelmOS
moves from ECS to the consolidated EC2 host. Applying it is a live AWS change
and requires explicit approval.

`consolidation.yaml` deliberately retains the three pre-existing application
ECR repositories on stack deletion or replacement, enables scan-on-push and
lifecycle retention, references the separately provisioned shared web
repository, and grants the existing EC2 host role only ECR pull actions plus
reads of explicitly listed HelmOS secret ARNs. It does not grant application S3
access because the initial deployment uses the backed-up local knowledge-base
directory.

Shared infrastructure already owns immutable ECR repository `helmos/prod/web`
and retained log group `/personal-projects/helmos` with seven-day retention.
This template takes their names as inputs and grants the host role only image
pull plus log stream/event writes; it deliberately does not create either
resource. Docker Compose sets `awslogs-create-group=false`, so retention and
deletion policy cannot silently drift into Docker daemon behaviour.

The repositories currently belong to the drifted `helmos-foundation` stack.
Do not create this stack normally: the repository names already exist. First
reconcile the deleted RDS resource in the old stack without recreating it, retain
and remove the ECR logical resources from that template, and then use a
CloudFormation resource import into this template. Use
`ImageTagMutability=MUTABLE` for the import so properties match the live
repositories; after import and drift verification, update the stack to the
default `IMMUTABLE` setting. Inspect every change set before execution.

The host deployment does not depend on completing that ownership transfer, but
no old HelmOS stack may be deleted until the ECR resources are protected here.
