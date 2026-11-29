# terraform-plan-summarizer

## Purpose
Turn a Terraform plan into a short, readable summary: how many resources will be added, changed,
destroyed or replaced, which attributes change, which replacements were forced by which attribute,
and a warning when stateful resources such as databases and buckets are about to be destroyed. The
markdown format is made for pasting into a pull request.

## Install
No dependencies beyond Python 3.11+. You need Terraform only to create the plan.

## Usage
```
terraform plan -out=plan.tfplan
terraform show -json plan.tfplan > plan.json

python terraform_plan_summarizer.py plan.json
terraform show -json plan.tfplan | python terraform_plan_summarizer.py
python terraform_plan_summarizer.py plan.json --only delete,replace
python terraform_plan_summarizer.py plan.json --format markdown > comment.md
python terraform_plan_summarizer.py plan.json --fail-on-destroy      # exit 1 if anything is destroyed
python terraform_plan_summarizer.py plan.json --max-attrs 20 --format json
```

- The totals follow Terraform's own counting: a replacement counts as one to add **and** one to
  destroy.
- Changes are grouped most dangerous first: replace, delete, update, create.
- A replacement shows what forced it, for example `[forced by: engine_version]`.
- Sensitive values are never printed (they show as `(sensitive)`), and values only known after
  the apply show as `(known after apply)`.
- Data sources are counted but not listed. Output changes get their own section.
- `--fail-on-destroy` makes the exit code 1 whenever something would be destroyed or replaced,
  which is a good guard for an automated pipeline.

## Example
`tfplan.json`

```
Plan: 5 to add, 1 to change, 2 to destroy (1 of them replacements)

Data-loss risk (stateful resources that will be destroyed):
  - aws_db_instance.main (replace)

REPLACE (1)
  ! aws_db_instance.main  [forced by: engine_version]
      endpoint: (none) -> (known after apply)
      engine_version: 14.9 -> 16.2

DELETE (1)
  - aws_security_group.legacy

UPDATE (1)
  ~ aws_instance.web
      instance_type: t3.micro -> t3.small
      tags.Team: (none) -> web

CREATE (4)
  + aws_s3_bucket.logs
  + random_password.db
  + module.network.aws_subnet.private[0]
  + module.network.aws_subnet.private[1]

1 data source(s) will be read.

OUTPUTS
  + db_endpoint: (known after apply)
  ~ web_ip: 10.0.0.5 -> 10.0.0.9
```

## Notes
- It reads the plan JSON only. It never runs Terraform and never touches your state.
- The sample plan is hand-written to show each case.
- Stateful resource types are recognised by name prefix (databases, storage, keys, volumes, and so
  on); a destroy on a type not in that list is still shown, just without the data-loss warning.
