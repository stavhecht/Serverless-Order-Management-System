# Serverless Order Management System

A web application where small businesses manage their orders. Each registered user is one business and can only reach its own orders.

## Architecture

```mermaid
flowchart LR
  GitHub -->|push to main| Amplify[Amplify Hosting]
  Amplify --> Browser[Web app]
  Browser -->|register, log in| Cognito
  Browser -->|ID token| API[API Gateway]
  API -.->|verify token| Cognito
  API --> Orders[Lambda: orders]
  API --> Subscription[Lambda: subscription]
  API --> Report[Lambda: report]
  API --> Scan[Lambda: scan]
  Orders --> DB[(DynamoDB: orders)]
  DB -->|stream: order deleted| Notify[Lambda: notify deletion]
  DB -->|stream: order deleted| Backup[Lambda: backup deletion]
  Notify --> SNS -->|email| Owner[Business owner]
  Subscription --> SNS
  Backup -->|TXT, kept 30 days| S3[(S3)]
  Report <-->|read TXT, save PDF, kept 1 year| S3
  Browser -->|temporary link| S3
  Scan --> Textract
  Scan -->|count per day| Counts[(DynamoDB: scans)]
```

### Design decisions

- **The business comes from the token.** `business_id` is the user's Cognito ID and `business_email` is their verified email. API Gateway verifies the token before any Lambda runs, and requests that try to set `business_id` are rejected.
- **`order_id` is the table's key**, so reading, updating and deleting one order is a direct lookup. The index `business_id-creation_date-index` returns one business's orders already sorted, a page at a time, without scanning the table.
- **Ownership is checked in the same DynamoDB operation as the update or delete.** Another business's order gives the same `404` as a missing one, so order IDs cannot be discovered.
- **Deletion is event-driven.** Deleting only removes the item. The table's stream then starts two separate Lambda functions, so the email and the backup never delay the user or each other, and each one retries on its own, one order at a time and a limited number of times. If every retry fails, the whole deleted order is kept for 30 days in the files bucket under `aws/lambda/`, and `ALERT_EMAIL` gets an email ([what to do](#when-a-deletion-fails)). This cannot help if S3 itself is what failed.
- **One SNS topic per business.** An email can only reach the business that owns the topic, and checking a subscription does not search through everyone else's. The topic exists only while the business is subscribed. Deleting it also cancels an unconfirmed subscription, which SNS's `Unsubscribe` cannot do.
- **Orders and accounts are protected.** The table and the user pool refuse to be deleted, and the table can be restored to any moment in the last 35 days.
- **Photo scans are limited.** Textract charges for every photo, so each business can scan 50 a day, and all businesses together about one per second.
- **Files are private.** Reports open through a link that expires after 15 minutes. S3 can be late in removing old files, so the report also skips backups older than 30 days.
- **Delivery is at least once.** A retry overwrites the same backup file, but in rare cases it can send an email twice.

### Extension: fill in an order from a photo

In **New order**, choose a photo of a written or printed order. **Amazon Textract** finds the customer, product and price and fills in the form. The user checks the details before saving.

## Deploy

### 1. Backend

Start the Learner Lab, open the AWS console in `us-east-1`, open **CloudShell** and run:

```bash
git clone https://github.com/stavhecht/Serverless-Order-Management-System.git
cd Serverless-Order-Management-System
ALERT_EMAIL=you@example.com ./deploy.sh
```

The script builds the PDF library, deploys `backend/template.yaml` (AWS SAM) with CloudFormation, and writes the backend's address to `web/config.js`. `ALERT_EMAIL` is told when a deleted order could not be backed up; confirm the subscription in the email AWS sends. After changing the backend, run `./deploy.sh` again; it keeps the address. If the `web/config.js` it prints is different from the one on GitHub, replace the one on GitHub. This happens when the backend was removed and deployed again. All functions use the existing `LabRole`.

If the first deployment fails, AWS cannot clean up the protected table and accounts by itself. Follow [Remove everything](#remove-everything), then run the script again.

### 2. Web application

1. In **AWS Amplify**, create a new app from **GitHub** and select this repository and the `main` branch.
2. If Amplify asks for build settings, leave the build command empty and set the output directory to `web`. The older Amplify Hosting reads this from `amplify.yml`.
3. Deploy, then open the address Amplify shows.

Amplify deploys again after every push to `main`.

### When a deletion fails

`ALERT_EMAIL` gets an email when a deleted order could not be backed up, or its owner could not be told. The email holds the file's `bucket` name and `key`. Find the cause in the function's CloudWatch logs and fix it. Then, within 30 days, run the function again with the saved order in CloudShell:

```bash
aws s3 cp "s3://<bucket>/<key>" failed.json
aws lambda invoke --function-name "$(jq -r .requestContext.functionArn failed.json)" \
  --cli-binary-format raw-in-base64-out --payload "$(jq -r .payload failed.json)" result.json
```

If the output has no `FunctionError`, it worked. The key in the email can be URL-encoded: write `%3A` as `:`.

### Remove everything

Delete the Amplify app. Turn off deletion protection for the `orders` table in DynamoDB and for the `order-management-users` user pool in Cognito. Empty the files bucket (`FilesBucketName` in the stack outputs), delete the `order-management` stack, then delete the `order-management-deploy-…` bucket and any `order-management-deletions-…` SNS topics.

## API

The base URL is `apiUrl` in `web/config.js`. Every request needs the header `Authorization: <ID token>`. To get a token from the command line for a registered user:

```bash
aws cognito-idp initiate-auth --region us-east-1 --client-id <clientId from web/config.js> \
  --auth-flow USER_PASSWORD_AUTH \
  --auth-parameters USERNAME=<email>,PASSWORD=<password> \
  --query AuthenticationResult.IdToken --output text
```

| Method | Path | Purpose | Success |
| --- | --- | --- | --- |
| POST | `/orders` | Create an order | `201`, the order |
| GET | `/orders` | List the business's orders, newest first | `200`, a page of orders |
| GET | `/orders/{order_id}` | Get one order | `200`, the order |
| PATCH | `/orders/{order_id}` | Update one or more details | `200`, the updated order |
| DELETE | `/orders/{order_id}` | Delete an order | `200`, a message |
| GET | `/subscription` | Get the subscription status | `200`, the status |
| POST | `/subscription` | Subscribe to deletion emails | `200`, the status |
| DELETE | `/subscription` | Unsubscribe | `200`, the status |
| POST | `/reports` | Create a PDF of deleted orders | `201`, a download link |
| POST | `/scans` | Read an order from a photo | `200`, the details found |

Errors return `{"message": "…"}` with `400` (invalid request), `401` (missing or invalid token), `404` (order not found), `429` (too many requests) or `500`.

### Orders

`POST /orders` needs all three fields. `PATCH /orders/{order_id}` accepts any of them.

```json
{"customer_name": "Dana Levi", "product_description": "Two dining chairs", "price": 120.5}
```

Both return the full order, as does `GET /orders/{order_id}`:

```json
{
  "order_id": "5eabfc87-fd72-4c48-8dcd-8aef1e01d444",
  "business_id": "5cd907cf-7c6a-4487-85f9-e531229a4fa6",
  "business_email": "owner@example.com",
  "customer_name": "Dana Levi",
  "product_description": "Two dining chairs",
  "price": 120.5,
  "creation_date": "2026-12-24T12:13:05.120394Z",
  "last_modified_date": "2026-12-24T12:13:05.120394Z"
}
```

`GET /orders?next_token=…` returns `{"orders": […], "next_token": "…"}`. A page has up to 50 orders. Leave `next_token` out for the first page; it is `null` on the last one.

`DELETE /orders/{order_id}` returns `{"message": "Order deleted.", "order_id": "…"}`.

### Subscription

All three methods take no body and return:

```json
{"status": "pending_confirmation", "email": "owner@example.com"}
```

`status` is `not_subscribed`, `pending_confirmation` (the link in the AWS email was not used yet) or `subscribed`.

### Reports

`POST /reports` takes no body:

```json
{
  "message": "Report created.",
  "order_count": 3,
  "download_url": "https://…",
  "expires_in_seconds": 900
}
```

With no deleted orders, `message` is "No deleted orders were found." and the PDF says the same.

### Scans

`POST /scans` takes a JPEG or PNG of up to 4 MB, encoded as base64: `{"image": "/9j/4AAQ…"}`. A detail that was not found, or a price that is unclear, is `null`.

```json
{"customer_name": "Dana Levi", "product_description": "Two dining chairs", "price": 120.5}
```

## Tests

```bash
pip install -r backend/requirements-dev.txt
pytest backend/tests
node --test tests/*.mjs
cfn-lint backend/template.yaml
```

GitHub runs them on every pull request and every push to `main`.
