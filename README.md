# Hands-on | Building resilient Amazon Bedrock APIs with throttling, caching, circuit breakers and AWS X-Ray

[Português (Brasil)](README.pt-BR.md)

When a customer asks a store how long delivery takes, the support team already knows the answer. The challenge is making that answer easy to find, whether someone asks in a chat window or an agent looks it up during a call.

An assistant can turn the store’s policies into short answers. During a sale, hundreds of customers may ask the same question. If the model slows down, every retry adds more work just when the service has the least room to spare. Which requests can we answer without calling the model again? And when should we stop trying?

## The experiment

We’ll send six questions through the same signed API twice. First, Amazon Nova Lite handles every request. Then we’ll reuse valid answers in DynamoDB. A separate warranty question lets us break the primary path, use Nova Micro and watch the application return to Lite. You’ll be able to tell a real HTTP 429 at the edge from a failure we deliberately inject inside Lambda.

**Level** Intermediate · **Time** 35–55 minutes · **Region** US East (N. Virginia), us-east-1 · **Budget** Allow US$0.01–0.50 for a short run with prompt cleanup, before credits. This is an estimate. Repeated tests, active dashboards, alarms, logs, traces and stored items can add charges.

## Request flow through API Gateway, Lambda and Amazon Bedrock

![The application checks the cache before consulting the circuit. Both models run through Bedrock Converse.](architecture/resilience-en.png)

*The application checks the cache before consulting the circuit. Both models run through Bedrock Converse.* · [Editable SVG](architecture/resilience-en.svg)

1. **CloudShell → API Gateway.** The client signs `POST /ask` with SigV4 and supplies an API key. IAM authorizes the caller. The key identifies the usage plan.

2. **API Gateway → Lambda.** The regional REST API can reject a burst before invoking the function. Accepted requests use a Lambda proxy integration.

3. **Lambda ↔ DynamoDB.** In protected mode, a valid hit ends the request. On a miss, the function reads the shared circuit and uses conditional writes for state changes.

4. **Lambda → Bedrock.** Lite is the primary model. Micro answers when retries run out or the circuit is open. Only completed Lite answers enter the cache.

5. **CloudWatch.** Lambda writes structured events. The dashboard also reads service metrics from the API, function and table. An alarm watches API 4XX errors.

6. **X-Ray.** The stage and function publish sampled traces. Follow a single request across these components and compare it with the time measured by the client.

## Prerequisites

- [ ] Sign in to an AWS sandbox with the [operator permissions](code/README.md). You’ll create a temporary IAM role. Check the selected account and Region before continuing.

- [ ] In **Amazon Bedrock → Model catalog**, check access to Nova Lite and Nova Micro v1 and the US [cross-Region inference profiles](https://docs.aws.amazon.com/bedrock/latest/userguide/cross-region-inference.html). Check organizational restrictions and model quotas in **Service Quotas**.

- [ ] Choose **US East (N. Virginia)**. Open **CloudShell** from the top bar and use the standard environment with a persistent home directory. Git, Python, boto3, the AWS CLI and session credentials are available there. No local installation is needed.

<details>
<summary>Text version of the flow</summary>

```mermaid
flowchart LR
    C[CloudShell] -->|SigV4| A[API Gateway]
    A --> L[Lambda]
    L <--> D[DynamoDB]
    L --> B[Bedrock]
    L --> W[CloudWatch]
    A --> X[X-Ray]
    L --> X
```

</details>

## Walkthrough

### 1. Deploy the REST API and inspect the stack

#### Explore the project

📂 **bedrock-resilience-lab/**<br>
├─ 📄 [`code/stack.py`](code/stack.py) — defines the API<br>
├─ 📄 [`code/worker.py`](code/worker.py) — handles inference and failures<br>
└─ 📄 [`lab.py`](lab.py) — deploys and runs probes

☁️ **What gets created** · `lab.py create` — API Gateway limits traffic, Lambda handles requests and DynamoDB stores state. Use CloudWatch logs and X-Ray traces to investigate latency.

Choose **Preferences → Largest** for easier reading. Run the commands below in one terminal. The [client](lab.py) builds a [CloudFormation template](code/stack.py) and saves the stack ID in `.lab.json`. Keep this private file until cleanup. The generated name begins with reslab-.

```bash
git clone https://github.com/higorbarbosa/bedrock-resilience-lab.git
cd bedrock-resilience-lab
ls -1
```

Check that the listing includes `code`. If it’s missing, check your directory with `pwd` before continuing.

```bash
python3 --version
aws --version
python3 lab.py create
```

![CloudFormation created the 15 resources. Run python3 lab.py status to reopen this inventory.](images/stack.png)

*CloudFormation created the 15 resources. Run python3 lab.py status to reopen this inventory.*

If creation stalls, open **CloudFormation → Stacks → your stack → Events**. Look for the first `CREATE_FAILED` event. Avoid running create a second time.

### 2. Check the two controls at the API boundary

```bash
python3 lab.py api
```

![AWS_IAM and the API key are both required. Tracing is active on the stage and the function.](images/api.png)

*AWS_IAM and the API key are both required. Tracing is active on the stage and the function.*

In **API Gateway → APIs → your REST API → Resources → /ask → POST → Method request**, inspect **Authorization** and **API key required**. Turning off the key requirement would bypass the key-specific limits. Removing IAM authorization would leave a key that AWS advises against using for authentication. Keep both enabled.

Open **Usage plans** and select the generated name. Rate controls the refill rate of the token bucket. Burst controls its capacity. These tokens represent requests, not model text. [Usage plan limits](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-api-usage-plans.html) are best effort. Never rely on them as a hard spending limit.

![The plan allows two requests per second with a burst target of three.](images/plan.png)

*The plan allows two requests per second with a burst target of three.*

### 3. Check readiness without calling a model

The key association can take several minutes to propagate. We saw alternating 403 and 200 responses during setup. To avoid mixing these with the benchmark, send six signed probes. The worker deliberately returns HTTP 503 before inference. Look for `Simulated503` on all six lines. A 403 means you should pause and check the setup.

```bash
python3 lab.py ready
```

![All six requests reached the worker without using model tokens. These probes count toward API 5XX metrics.](images/ready.png)

*All six requests reached the worker without using model tokens. These probes count toward API 5XX metrics.*

### 4. Measure the same six requests twice

Read `QUESTIONS` in [worker.py](code/worker.py). Each English prompt includes a policy and asks for one number. Delivery takes 3 days, returns are accepted for 30 days and free shipping starts above US$50. We deliberately repeat delivery and returns. Both batches use the same API limits, Lite v1, temperature zero and a 24-token output ceiling.

```bash
python3 lab.py baseline
```

![Every request reached Lite, including the third delivery question.](images/baseline.png)

*Every request reached Lite, including the third delivery question.*

Run the protected batch once, starting with an empty table. Watch the path column. A dash in the model column means that no inference took place.

```bash
python3 lab.py protected
```

![Three cache hits returned the same answers in 42, 36 and 38 ms.](images/protected.png)

*Three cache hits returned the same answers in 42, 36 and 38 ms.*

```bash
python3 lab.py state
```

![Three policy answers share a table with the CLOSED circuit. Only cache entries have an expires attribute.](images/cache.png)

*Three policy answers share a table with the CLOSED circuit. Only cache entries have an expires attribute.*

The cache key combines the demo namespace, policy version, model and question ID. Lambda checks expiry on every read because [DynamoDB TTL](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/TTL.html) deletes expired records asynchronously. Disabling TTL would leave stale rows in storage. For real users, include the tenant, authorization scope and all inputs that affect the answer. Invalidate entries when a policy changes.

### 5. Compare latency and token charges

```bash
python3 lab.py report
```

![Both paths returned six HTTP 200 responses. Only three protected requests consumed tokens.](images/cost.png)

*Both paths returned six HTTP 200 responses. Only three protected requests consumed tokens.*

| Six requests | Calls | Hits | Input / output tokens | p50 | p95 | Inference (USD) |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 6 | 0 | 125 / 21 | 346 ms | 402 ms | 0.00001254 |
| Protected | 3 | 3 | 64 / 11 | 197.5 ms | 403 ms | 0.00000648 |

The median fell by 42.9%, but the slowest request still needed Lite and two DynamoDB reads. With six samples, nearest-rank p95 equals the maximum. These sequential runs put the baseline first. For a production decision, randomize the order, model realistic repetition and test under concurrency.

The [12 observations](sample.csv) are from December 27, 2026 in us-east-1. We assumed US$0.06 per million input tokens and US$0.24 per million output tokens for Lite. The savings of US$0.00000606 exclude API requests, compute, DynamoDB, monitoring and data transfer. Check [Bedrock](https://aws.amazon.com/bedrock/pricing/) and [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/) prices. Run the offline check below to reproduce the table.

```bash
python3 code/test_sample.py
```

### 6. Send a bounded burst

Within five minutes of the protected batch, run this command once. It starts 12 concurrent requests for delivery. If the cache has expired, accepted calls may invoke Lite again. Leave a few seconds between experiments so the bucket can refill.

```bash
python3 lab.py burst
```

![Six calls reached the cache and six received HTTP 429. Your split may differ.](images/burst.png)

*Six calls reached the cache and six received HTTP 429. Your split may differ.*

Burst is a target, so seeing more than three accepted requests is possible. A cache hit still needs to pass API Gateway. These 429 responses tell us about the API boundary. They give us no evidence that the Bedrock quota was exhausted.

### 7. Separate transient failures from persistent ones

Now a customer asks how long the warranty lasts. The correct answer is 12 months. The client sets a fault flag that skips the primary call inside Lambda. The model service stays healthy. First, observe the baseline without recovery logic.

```bash
python3 lab.py control
```

![The client received a 503. One simulated attempt made zero Bedrock calls.](images/control.png)

*The client received a 503. One simulated attempt made zero Bedrock calls.*

```bash
python3 lab.py once
```

![The first attempt failed locally. After 161 ms of jitter, Lite returned 12 on the only real model call.](images/retry.png)

*The first attempt failed locally. After 161 ms of jitter, Lite returned 12 on the only real model call.*

The worker allows one retry with a uniform delay from 0 to 250 ms. It disables SDK retries for Bedrock so the counts stay clear. With a larger retry budget, increase the delay ceiling exponentially, cap it and honor the caller’s deadline. The example retries only selected service errors. Authentication failures and invalid inputs need correction.

### 8. Open the shared circuit

The successful retry cached the warranty. Run reset here so the next request reaches the fault injection code. It clears the dedicated lab table, including the circuit, and leaves the local measurements intact. Keep the next tests sequential.

```bash
python3 lab.py reset
python3 lab.py fail
```

![Both Lite attempts failed before inference. Nova Micro answered 12 in a real fallback call.](images/fallback.png)

*Both Lite attempts failed before inference. Nova Micro answered 12 in a real fallback call.*

```bash
python3 lab.py state
```

![The breaker counts one exhausted request even though there were two attempts. It remains CLOSED.](images/first.png)

*The breaker counts one exhausted request even though there were two attempts. It remains CLOSED.*

Run all three commands together. The second exhausted request opens the circuit for 30 seconds. The third command sends a healthy request during this interval.

```bash
python3 lab.py fail
python3 lab.py state
python3 lab.py bypass
```

![The second failure also used Micro. Fallback answers deliberately stay out of the cache.](images/second.png)

*The second failure also used Micro. Fallback answers deliberately stay out of the cache.*

![The circuit is OPEN. The until field stores the earliest probe time in Unix seconds.](images/open.png)

*The circuit is OPEN. The until field stores the earliest probe time in Unix seconds.*

![Zero primary attempts and one real Micro call show that the open circuit skipped Lite.](images/bypass.png)

*Zero primary attempts and one real Micro call show that the open circuit skipped Lite.*

### 9. Let a probe restore service

```bash
sleep 31
date -u +%s
python3 lab.py state
```

![The current timestamp has passed until. The state stays OPEN until a request arrives.](images/deadline.png)

*The current timestamp has passed until. The state stays OPEN until a request arrives.*

```bash
python3 lab.py recover
python3 lab.py state
```

![The probe flag shows that this invocation claimed HALF_OPEN and received a real answer from Lite.](images/probe.png)

*The probe flag shows that this invocation claimed HALF_OPEN and received a real answer from Lite.*

![Version 4 records the return to CLOSED and the failure count is zero.](images/closed.png)

*Version 4 records the return to CLOSED and the failure count is zero.*

Open **DynamoDB → Tables → your table → Explore table items** and choose **Run**. Compare the two records. The cache expires after five minutes. The circuit remains in the table and uses until only in OPEN and `HALF_OPEN`.

![The warranty answer and circuit state use different partition keys.](images/items.png)

*The warranty answer and circuit state use different partition keys.*

Read `set_gate` in the worker. A [conditional write](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Expressions.ConditionExpressions.html) checks the version before claiming the probe. A competing request that loses the claim uses Micro. A failed probe reopens the circuit. This small example can undercount simultaneous failures when writes conflict. Before scaling, handle contention, scope circuits by dependency and protect the fallback itself. Both models share Bedrock, so a regional outage could affect both.

### 10. Reconstruct a request with logs and traces

```bash
python3 lab.py logs
```

![Follow the warranty rows from unavailable through retry, fallback and bypass. This snapshot preceded recovery.](images/logs.png)

*Follow the warranty rows from unavailable through retry, fallback and bypass. This snapshot preceded recovery.*

In **CloudWatch → Logs → Log groups**, open /aws/lambda/ followed by your stack name. Match the trace field with a request in the terminal. Attempts counts primary attempts, injected counts synthetic failures and calls counts actual SDK calls, including Micro. The worker omits the question text but logs synthetic answers. Redact sensitive output before using real data.

```bash
python3 lab.py trace
```

![Three sampled traces link the API stage and Lambda. IDs vary with each run.](images/trace.png)

*Three sampled traces link the API stage and Lambda. IDs vary with each run.*

Open **CloudWatch → X-Ray traces → Traces**. Select the time range covering the lab and open a matching trace ID. Compare the stage with the function in **Segments Timeline**. These intervals overlap. Adding them would count some time twice.

![The stage took 337 ms. The Lambda service interval of 329 ms sits inside it.](images/timeline.png)

*The stage took 337 ms. The Lambda service interval of 329 ms sits inside it.*

[Active tracing](https://docs.aws.amazon.com/lambda/latest/dg/services-xray.html) samples requests. To isolate the Bedrock and DynamoDB calls within the handler, add OpenTelemetry client spans. This stack only enables the managed API Gateway and Lambda segments.

### 11. Read the dashboard and investigate the alarm

Open **CloudWatch → Dashboards → your stack name**. Select **1h**, then refresh after a few minutes. Compare the request count, API latency, function activity and table capacity. For a closer look, select the interval around the burst.

![Four widgets show service metrics during the experiment. The graph resolution is one minute.](images/dashboard.png)

*Four widgets show service metrics during the experiment. The graph resolution is one minute.*

```bash
python3 lab.py metrics
python3 lab.py alarm
```

![This hour includes setup attempts. The API counted 55 requests and Lambda recorded 33 invocations.](images/metrics.png)

*This hour includes setup attempts. The API counted 55 requests and Lambda recorded 33 invocations.*

Why did Lambda show zero errors when the API returned 5XX responses? The handler successfully returned a proxy payload with `statusCode` 503. That is different from an unhandled exception in Lambda. Our 22 client errors also include early 403 responses. Use the burst output to count the six 429 responses.

![The first alert included setup errors. Check the timestamps before attributing an alarm to the burst.](images/alarm.png)

*The first alert included setup errors. Check the timestamps before attributing an alarm to the burst.*

Open **CloudWatch → Alarms → All alarms**, select the generated name and inspect **History**. A single 4XX response within a minute is enough to trigger this demonstration alarm. Missing data is treated as nonbreaching. The stack sends no notifications. In production, track rates with a minimum request volume and monitor Bedrock throttles separately.

![The one-minute sum crossed the threshold. The alarm returned to OK later in the run.](images/threshold.png)

*The one-minute sum crossed the threshold. The alarm returned to OK later in the run.*

### 12. Clean up

Check the stack name against your inventory. In the original directory, run both commands and wait for `DELETE_COMPLETE`. If you lose the inventory, identify your own stack by name and creation time in CloudFormation and delete it there.

```bash
python3 lab.py delete
python3 lab.py verify
```

![CloudFormation reported DELETE_COMPLETE for the stack and all 15 resources, including the API key, role, log group and dashboard.](images/clean.png)

*CloudFormation reported DELETE_COMPLETE for the stack and all 15 resources, including the API key, role, log group and dashboard.*

Save any measurements you need and remove the disposable clone from CloudShell. Historical metrics, traces and stack records expire under AWS retention policies.

## Troubleshooting

- **403.** Check the usage plan association, API key permissions, SigV4 and `execute-api:Invoke`. Wait a few minutes and retry ready. For a partial batch, archive `.lab-results` under a fresh name, run reset and repeat both batches.

- **AccessDeniedException.** Check the worker role, model access and organizational policies in destination Regions. A fallback cannot repair missing permissions.

- **Unexpected hit or missing probe.** Run reset, repeat both fail requests and run bypass within 30 seconds. Wait 31 seconds before recover. If a trace is missing, allow for sampling and ingestion delay.

- **DELETE_FAILED.** Inspect CloudFormation Events, resolve the dependency and retry deletion before discarding the inventory.

## AIP-C01 exam tips

- A client exceeding a request rate and a model exceeding a token quota need different controls. Identify the service returning the error first.

- A retry addresses a transient failure within one request. A shared circuit protects later requests. A fallback keeps a simpler path available if it meets the same safety and quality requirements.

- Use metrics for trends, logs for individual routing decisions and traces for time spent across services.

## Summary

For this store, three repeat questions avoided inference. The customer asking about a warranty still got 12 months from Micro while the circuit was open. Before deploying this pattern, check how often your questions actually repeat and whether the alternate model can answer them reliably. Those two measurements determine how much protection the design buys you.
