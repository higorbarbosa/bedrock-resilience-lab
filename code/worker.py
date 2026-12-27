"""Fixed synthetic workload. Only the signed sandbox client should call this API."""
import json
import os
import random
import time

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

db = boto3.resource('dynamodb').Table(os.environ['TABLE'])
runtime = boto3.client('bedrock-runtime', config=Config(
    retries={'total_max_attempts': 1}, connect_timeout=2, read_timeout=4))
QUESTIONS = {
    'delivery': 'Delivery takes 3 days. How many days does delivery take?',
    'returns': 'Returns are accepted for 30 days. How long can I return a product?',
    'shipping': 'Shipping is free above USD 50. What is the threshold in USD?',
    'warranty': 'The warranty lasts 12 months. How long is the warranty?'
}
GATE = {'pk': 'circuit#lite'}
TRANSIENT = {'ThrottlingException', 'ServiceUnavailableException', 'InternalServerException'}


def read(key):
    return db.get_item(Key=key, ConsistentRead=True).get('Item', {})


def set_gate(before, state, failures=0):
    # Compare-and-swap. A stale response must never overwrite a newer state.
    now = int(time.time())
    item = dict(GATE, state=state, failures=failures, until=now+30,
                version=int(before.get('version', 0))+1)
    args = dict(Item=item, ConditionExpression='attribute_not_exists(pk)')
    if before:
        args.update(ConditionExpression='version = :v',
                    ExpressionAttributeValues={':v': before['version']})
    try:
        db.put_item(**args)
        return item
    except db.meta.client.exceptions.ConditionalCheckFailedException:
        return None


def invoke(model, question, result):
    result['calls'] += 1
    response = runtime.converse(
        modelId='us.amazon.nova-' + model + '-v1:0',
        messages=[{'role': 'user', 'content': [{'text': question+' Reply with just the number.'}]}],
        inferenceConfig={'temperature': 0, 'maxTokens': 24})
    usage = response['usage']
    result.update(model=model, answer=response['output']['message']['content'][0]['text'].strip(),
                  input=usage['inputTokens'], output=usage['outputTokens'], stop=response['stopReason'])


def process(job, r):
    q = QUESTIONS[job['case']]
    fault = job.get('fault', 'none')
    protected = job['mode'] == 'protected'
    key = {'pk': 'demo#v1#lite#'+job['case']}
    gate = {}
    if protected:
        item = read(key)
        if item.get('expires', 0) > time.time():
            r.update(path='cache', answer=item['answer'])
            return
        gate = read(GATE)
        if gate.get('state') in ('OPEN', 'HALF_OPEN'):
            gate = set_gate(gate, 'HALF_OPEN') if gate['until'] <= time.time() else None
            if not gate:
                r['path'] = 'bypass'
                return invoke('micro', q, r)
            r['probe'] = True

    for attempt in range(2 if protected else 1):
        r['attempts'] += 1
        if fault == 'persistent' or (fault == 'once' and not attempt):
            r['injected'] += 1
            r['reason'] = 'Simulated503'
        else:
            try:
                invoke('lite', q, r)
            except ClientError as e:
                r['reason'] = e.response['Error']['Code']
                if r['reason'] not in TRANSIENT:
                    raise
            else:
                r['path'] = 'primary'
                if protected:
                    if gate.get('state') != 'CLOSED' or gate.get('failures'):
                        set_gate(gate, 'CLOSED')
                    if r['stop'] == 'end_turn':
                        db.put_item(Item=dict(key, answer=r['answer'], expires=int(time.time())+300))
                return
        if protected and attempt == 0:
            r['delay_ms'] = random.randint(0, 250)
            time.sleep(r['delay_ms']/1000)
    if not protected:
        r['path'] = 'unavailable'
        return
    count = int(gate.get('failures', 0))+1
    set_gate(gate, 'OPEN' if count >= 2 or r.get('probe') else 'CLOSED', count)
    r['path'] = 'fallback'
    invoke('micro', q, r)


def handler(event, context):
    start = time.monotonic()
    job = json.loads(event.get('body') or '{}')
    if not isinstance(job, dict) or job.get('case') not in tuple(QUESTIONS) or job.get('mode') not in ('baseline','protected') or job.get('fault','none') not in ('none','once','persistent'):
        return {'statusCode': 400, 'body': 'Invalid test'}
    result = dict(job=job['case'], mode=job['mode'], path='error', calls=0,
                  attempts=0, injected=0, input=0, output=0, model='-', answer='-')
    try:
        process(job, result)
    except ClientError as exc:
        result.update(path='error', reason=exc.response['Error']['Code'])
    result['ms'] = round((time.monotonic()-start)*1000)
    result['trace'] = os.getenv('_X_AMZN_TRACE_ID','').split(';')[0].removeprefix('Root=')
    print(json.dumps(result))
    return {'statusCode': 503 if result['path'] in ('error','unavailable') else 200,
            'body': json.dumps(result)}
