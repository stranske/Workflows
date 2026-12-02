# Workflow documentation template

Use this outline when an operator needs instructions beyond the workflow's [catalog entry](../ci/WORKFLOWS.md). For a new definition, choose its area, number, filename and Actions display name before documenting callers. [WFv1 naming and compatibility](../WORKFLOW_GUIDE.md#wfv1-naming-scheme)

## Name and purpose

Use the exact Actions display name as the guide title. Link the YAML and identify where it runs (Workflows, a consumer, or an integration repository). Say who uses its result, what task it completes and where the reader can see success.

## Trigger and dependencies

Identify the event or upstream caller. Record the conditions that select, skip or pause this work. For a reusable call, show the filename and ref. For a completion listener, show the upstream Actions display name. For a dispatch, identify the sender and inputs. For a handoff through a label, comment or artifact, name the writer, the reader and what the reader checks. Add the route to the [workflow dependency map](../ci/WORKFLOW_SYSTEM.md#topology-at-a-glance).

For example, a pull request starts [Gate](../../.github/workflows/pr-00-gate.yml). When Python CI applies, Gate calls [Reusable 10 Python CI](../../.github/workflows/reusable-10-ci-python.yml) in the same run. Gate's `summary` job publishes the required check. [Maint 46](../../.github/workflows/maint-46-post-ci.yml) listens for Gate completion and inspects the upstream run separately. The [Gate job map](../ci/WORKFLOWS.md#gate-job-map) shows what to inspect at each step.

## Running it

Give one supported invocation or ordinary event with a real example input. For automatic workflows, explain which change creates that event. For reusable workflows, link a working caller. Document required inputs, defaults, permissions, secrets by name, and any repository-specific settings that affect the example.

First-party templates call shared workflows at `@main`. For a caller pinned to a SHA, record who updates it and whether the helper checkout requires the same ref. [Integration policy](../INTEGRATION_GUIDE.md)

## Output and troubleshooting

Name the check, job output, artifact or receiving change the operator should inspect. Give one expected success and one failure or intentional skip, with a way to distinguish them. Include retention or expected runtime when it affects the operator's next action. For a workflow that updates another repository, identify the receiving branch and how to verify the change there.

## Compatibility and migration

For changes to a filename, Actions display name, input, output or required check, identify its callers and listeners, their migration order, and the run or receiving revision that demonstrates the new route. Preserve links to historical results at their original revision.
