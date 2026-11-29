# Capability Bundle v1

`capability-bundle/v1` is the neutral Workflows contract for portable, deterministic keepalive capability fragments. A bundle may carry task and acceptance fragments plus gate/playbook references, but it must not carry local posterior weights, credentials, raw prompts, or autonomous local-control commands.

Required fields:

- `capability_id`, `version`, and `content_hash`
- deterministic `selector` predicates such as repo, agent, mode, and labels
- `owner`, `fragments`, `gates`, and `rollback`
- optional `expires_at` and `playbooks`

The content hash is `sha256:` over the canonical JSON payload excluding `content_hash`. When a caller passes `capability_bundles_json`, keepalive metrics record the selected bundle IDs/hashes (the `applied` list from `selectCapabilityBundles`) and the rejected reasons. That is caller-supplied selection evidence: it tells "no bundle matched" from "bundle selected", not whether a bundle changed a prompt. No workflow renders bundle fragments into a prompt: the keepalive prompt composer and its fragment renderer were retired (#5493 and the follow-up cleanup), and `.github/scripts/capability_bundle.js` keeps only validation, hashing, loading and selection.
