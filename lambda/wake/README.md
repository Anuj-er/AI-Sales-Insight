# Wake Lambda — manual deploy (do not run Terraform for this)

This Lambda is the only always-on piece of wake-on-demand. It lives in
AWS Lambda's free tier (1M requests/month free) and only starts one EC2
instance, only when that instance is stopped.

## What it does

- `POST` to the Lambda Function URL with header `x-wake-secret: <WAKE_SECRET>`
- If the instance is `stopped` → `StartInstances`, returns `{"status": "starting"}`
- If it is `pending`, `running`, or anything else → no start call, returns the current state and public IP
- Wrong or missing secret → 401. No secret configured → 401 (fail closed).

No other AWS action is possible from this function. See `iam-policy.json`.

## Deploy — run these once, by hand, in ap-south-1

1. Create the IAM role (replace `<ACCOUNT_ID>` and `<INSTANCE_ID>` first
   in `iam-policy.json`, and use your real instance ID from
   `terraform output instance_id`):

```bash
aws iam create-role --role-name sales-insight-wake \
  --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'

aws iam put-role-policy --role-name sales-insight-wake \
  --policy-name wake-only-this-instance \
  --policy-document file://lambda/wake/iam-policy.json

aws iam attach-role-policy --role-name sales-insight-wake \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
```

2. Package and create the function:

```bash
cd lambda/wake
pip install -r requirements.txt -t package/
cp handler.py package/
cd package && zip -r ../wake.zip . && cd ..

aws lambda create-function --function-name sales-insight-wake \
  --runtime python3.11 --handler handler.handler \
  --role arn:aws:iam::<ACCOUNT_ID>:role/sales-insight-wake \
  --zip-file fileb://wake.zip --timeout 15 --memory-size 128 \
  --environment "Variables={EC2_INSTANCE_ID=<INSTANCE_ID>,AWS_REGION=ap-south-1,WAKE_SECRET=<a long random string>}"
```

3. Give it a public URL and note the URL:

```bash
aws lambda create-function-url-config --function-name sales-insight-wake \
  --auth-type NONE

aws lambda add-permission --function-name sales-insight-wake \
  --statement-id function-url --action lambda:InvokeFunctionUrl \
  --principal "*" --function-url-auth-type NONE
```

`--auth-type NONE` is safe here because the shared secret is checked in
`handler.py` and the Vercel route is the only caller that knows it.

4. Set the Vercel environment variables (server-side only, never in the
   browser or in git):

- `WAKE_URL` = the Function URL from step 3
- `WAKE_SECRET` = the same long random string from step 2

If `WAKE_URL` is not set on Vercel, the site behaves as before: the
frontend shows the backend as unavailable and retries `/health` every 30s,
but no EC2 start is issued.

## Updating

```bash
cd lambda/wake
cp handler.py package/
cd package && zip -r ../wake.zip . && cd ..
aws lambda update-function-code --function-name sales-insight-wake \
  --zip-file fileb://wake.zip
```

## Tests

No AWS calls are made by the tests — the EC2 client is faked:

```bash
python -m pytest lambda/wake/tests -v
```
