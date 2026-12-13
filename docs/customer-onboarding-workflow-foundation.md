# Customer onboarding workflow foundation

This change prepares the existing customer onboarding workflow for two intake
channels that share the same customer record, workflow execution, documents,
and verification process:

- `STAFF_ASSISTED`: an employee creates the customer profile while the
  customer is present at a branch or service desk. This is the default for the
  existing staff-created customer flow. No customer portal invitation is
  required for this channel.
- `CUSTOMER_SELF_SERVICE`: staff initiate the same onboarding journey for a
  customer who will complete profile details and upload documents through a
  future invitation-based portal. This value is recorded now; the separate
  customer invitation and public portal are not implemented in this phase.

## What changed

1. An administrator can initialize the baseline customer onboarding workflow
   for the current tenant. The operation is idempotent.
2. A tenant without a workflow receives the existing seven-step baseline in
   `DRAFT` status. An administrator can edit it with the existing workflow API
   and activate it using `PATCH /api/v1/workflows/{workflow_id}/status` with
   `{"status":"ACTIVE"}`. Existing active workflows are returned unchanged.
3. Starting onboarding accepts an optional `intake_channel`. Omitting the body
   preserves compatibility and defaults to `STAFF_ASSISTED`.
4. The intake channel is stored in the workflow execution's existing JSONB
   `context`, so no new database migration is required.
5. A consolidated progress endpoint returns the customer, latest workflow
   execution, intake channel, document counts by status/category, and
   verification-case counts by status.

## API walkthrough

All routes below require an authenticated staff session unless stated otherwise.

### 1. Initialize the workflow for a tenant

```http
POST /api/v1/customers/onboarding/workflow/initialize
```

The first call creates the baseline workflow in `DRAFT` when that tenant has no
customer onboarding workflow. Repeated calls return the same workflow without
creating duplicates. If the workflow is in draft status, review or customize
its steps with the existing `/api/v1/workflows` endpoints, then activate it:

```http
PATCH /api/v1/workflows/{workflow_id}/status
Content-Type: application/json

{"status":"ACTIVE"}
```

### 2. Create a customer using the existing customer endpoint

```http
POST /api/v1/customers
Content-Type: application/json

{
  "first_name": "Amina",
  "last_name": "Example",
  "email": "amina@example.com",
  "phone_number": "+249900000000",
  "country_of_residence": "Sudan"
}
```

The existing customer create authorization still applies. The staff-assisted
path uses this same endpoint; it does not require the customer to create a
FinPilot staff account.

### 3. Start onboarding as staff-assisted

```http
POST /api/v1/customers/{customer_id}/onboarding
Content-Type: application/json

{"intake_channel":"STAFF_ASSISTED"}
```

For the future invitation-based route, the same endpoint can record:

```json
{"intake_channel":"CUSTOMER_SELF_SERVICE"}
```

This second value is only the workflow's intake metadata in this phase. It does
not send an invitation or grant an external customer access to the API.

### 4. Read the consolidated progress response

```http
GET /api/v1/customers/{customer_id}/onboarding/progress
```

The response contains the customer profile, latest execution (if one exists),
intake channel, document totals grouped by status and document category, and
verification-case totals grouped by status. This is intended to be the primary
data source for the future customer onboarding workspace.

## Important scope boundary

This is the workflow foundation, not the complete customer portal. The
following work remains for later phases:

- customer invitation tokens, email delivery, expiry, resend and revocation;
- customer-facing portal session and public profile/document endpoints;
- configurable mandatory document requirements per workflow/customer country;
- business-condition gates that prevent advancing until required documents and
  verification decisions are complete;
- staff workspace screens and role-specific branch employee permissions;
- final approval orchestration that synchronizes customer status and workflow
  completion.

The current generic workflow engine still controls step ordering and role
assignment. The progress endpoint reports the underlying document and
verification state; it does not yet enforce document/verification prerequisites
when a workflow step is advanced.
