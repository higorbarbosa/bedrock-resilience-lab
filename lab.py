"""Run from CloudShell in us-east-1. Local inventory is private."""
import concurrent.futures as futures
import datetime as dt
import json
import secrets
import statistics
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

sys.path.insert(0,'code')
from stack import build

region='us-east-1'
session=boto3.Session(region_name=region)
client=session.client
cf=client('cloudformation')
ap=client('apigateway')
inv=Path('.lab.json')
results=Path('.lab-results')
cmd=sys.argv[1]
if cmd=='create':
    if inv.exists():
        sys.exit('Existing inventory. Check status or clean up first.')
    name='reslab-'+secrets.token_hex(4)
    print('Creating',name,flush=True)
    sid=cf.create_stack(StackName=name,TemplateBody=json.dumps(build(name)),Capabilities=['CAPABILITY_IAM'])['StackId']
    inv.write_text(json.dumps(dict(name=name,sid=sid)))
    results.write_text('')
    cf.get_waiter('stack_create_complete').wait(StackName=sid,WaiterConfig={'Delay':5,'MaxAttempts':90})
d=json.loads(inv.read_text())
name=d['name']
sid=d['sid']
if cmd=='delete':
    print('Removing only',name,flush=True)
    cf.delete_stack(StackName=sid)
    cf.get_waiter('stack_delete_complete').wait(StackName=sid,WaiterConfig={'Delay':5,'MaxAttempts':100})
if cmd in ('delete','verify'):
    print(name,cf.describe_stacks(StackName=sid)['Stacks'][0]['StackStatus'])
    for item in cf.list_stack_resources(StackName=sid)['StackResourceSummaries']:
        print(item['LogicalResourceId'].ljust(20),item['ResourceStatus'])
    sys.exit()
stack=cf.describe_stacks(StackName=sid)['Stacks'][0]
print(name,stack['StackStatus'],region)
if stack['StackStatus']!='CREATE_COMPLETE':
    sys.exit('Check stack Events')
d.update({i['OutputKey']:i['OutputValue'] for i in stack['Outputs']})
table=session.resource('dynamodb').Table(name)
cw=client('cloudwatch')
now=lambda:dt.datetime.now(dt.timezone.utc)
group='/aws/lambda/'+name
if cmd in ('status','create'):
    for item in sorted(cf.list_stack_resources(StackName=sid)['StackResourceSummaries'],key=lambda r:r['LogicalResourceId']):
        print(item['LogicalResourceId'].ljust(16),item['ResourceType'].ljust(35),item['ResourceStatus'])
elif cmd=='api':
    api=d['ApiId']
    print('REST API',api,'stage lab   X-Ray:',ap.get_stage(restApiId=api,stageName='lab')['tracingEnabled'])
    resource=next(x for x in ap.get_resources(restApiId=api)['items'] if x['path']=='/ask')
    m=ap.get_method(restApiId=api,resourceId=resource['id'],httpMethod='POST')
    print('POST /ask',m['authorizationType'],'API key required:',m['apiKeyRequired'],m['methodIntegration']['type'])
    print('Usage plan',ap.get_usage_plan(usagePlanId=d['PlanId'])['throttle'])
    f=client('lambda').get_function_configuration(FunctionName=name)
    print('Lambda',f['Runtime'],f['MemorySize'],'MB',f['Timeout'],'s',f['TracingConfig'])
    print('DynamoDB',client('dynamodb').describe_time_to_live(TableName=name)['TimeToLiveDescription'])
elif cmd=='state':
    for item in table.scan(ConsistentRead=True)['Items']:
        print(item['pk'])
        for k,v in item.items():
            if k!='pk': print('  ',k,v)
elif cmd=='report':
    rows=[json.loads(l) for l in results.read_text().splitlines()]
    print('Mode         N   HTTP200   Calls   Hits   In   Out   p50 ms   p95 ms   Model USD')
    for m in ['baseline','protected']:
        batch=[r for r in rows if r['batch']==m]
        if len(batch)!=6:sys.exit('Need exactly one complete run of each batch')
        ms=sorted(r['elapsed'] for r in batch)
        total=lambda k:sum(r[k] for r in batch)
        price=sum((r['input']+4*r['output'])*(.06 if r['model']=='lite' else .035) for r in batch)/1e6
        print(f"{m:12} 6 {sum(r['status']==200 for r in batch):7} {total('calls'):7} {sum(r['path']=='cache' for r in batch):6} {total('input'):4} {total('output'):5} {statistics.median(ms):8} {ms[-1]:8} {price:11.8f}")
    print('Token estimate only. p95 = maximum for six observations.')
elif cmd=='logs':
    events=client('logs').filter_log_events(logGroupName=group,filterPattern='{ $.path = "*" }',limit=100)['events']
    print('Mode        Question     Path          Attempts   Injected   Model   Handler ms')
    for e in events[-16:]:
        r=json.loads(e['message'])
        print(f"{r['mode']:12}{r['job']:13}{r['path']:16}{r['attempts']:6}{r['injected']:11}    {r['model']:8}{r['ms']}")
elif cmd=='trace':
    ids=list(dict.fromkeys([json.loads(l).get('trace') for l in results.read_text().splitlines()]))
    xr=client('xray')
    count=0
    for i in range(0,len(ids),5):
        for tr in xr.batch_get_traces(TraceIds=[s for s in ids[i:i+5] if s])['Traces']:
            print(tr['Id'],round(tr['Duration']*1000),'ms')
            for s in tr['Segments']:
                seg=json.loads(s['Document'])
                print('  ',seg.get('origin','service'),seg['name'])
            count+=1
            if count==3:sys.exit()
    if not count:print('No sampled trace yet. Wait and retry.')
elif cmd=='alarm':
    alarm=cw.describe_alarms(AlarmNames=[name])['MetricAlarms'][0]
    print(alarm['MetricName'],alarm['StateValue'],alarm['StateReason'])
    for h in cw.describe_alarm_history(AlarmName=name,HistoryItemType='StateUpdate')['AlarmHistoryItems'][:6]:
        print(h['Timestamp'].strftime('%H:%M:%S UTC'),h['HistorySummary'])
elif cmd=='metrics':
    for ns,dimension,metrics in [('ApiGateway','ApiName',['Count','4XXError','5XXError']),('Lambda','FunctionName',['Invocations','Errors','Throttles'])]:
        for metric in metrics:
            pts=cw.get_metric_statistics(Namespace='AWS/'+ns,MetricName=metric,Dimensions=[dict(Name=dimension,Value=name)],StartTime=now()-dt.timedelta(hours=1),EndTime=now(),Period=60,Statistics=['Sum'])['Datapoints']
            print(ns.ljust(12),metric.ljust(15),sum(p['Sum'] for p in pts) if pts else 'No datapoints')
else:
    key=ap.get_api_key(apiKey=d['KeyId'],includeValue=True)['value']
    url='https://'+d['ApiId']+'.execute-api.us-east-1.amazonaws.com/lab/ask'
    creds=session.get_credentials().get_frozen_credentials()
    def ask(case,mode='protected',fault='none'):
        body=json.dumps(dict(case=case,mode=mode,fault=fault)).encode()
        request=AWSRequest(method='POST',url=url,data=body,headers={'Content-Type':'application/json','x-api-key':key})
        SigV4Auth(creds,'execute-api',region).add_auth(request)
        start=time.monotonic()
        try:
            resp=urllib.request.urlopen(urllib.request.Request(url,body,dict(request.headers)),timeout=30)
        except urllib.error.HTTPError as err:
            resp=err
        result=json.load(resp)
        result.update(status=resp.code,batch=cmd,elapsed=round((time.monotonic()-start)*1000))
        return result
    def record(r):
        with results.open('a') as f:print(json.dumps(r),file=f)
        if cmd in ('baseline','protected','burst'):
            print(r['status'],r.get('job','-').ljust(10),r.get('path',r.get('message','-')).ljust(18),
                  r.get('model','-').ljust(6),'answer',r.get('answer','-'),' | ',r['elapsed'],'ms',flush=True)
        else:print(json.dumps(r,indent=2))
    if cmd in ('baseline','protected'):
        if any(json.loads(line)['batch']==cmd for line in results.read_text().splitlines()):
            sys.exit('Batch already recorded. Archive .lab-results and reset before repeating both batches.')
        for case in ['delivery','returns','delivery','shipping','returns','delivery']:
            row=ask(case,cmd)
            if row['status']!=200:
                sys.exit(f"HTTP {row['status']} {row.get('reason','')}. Wait for key propagation if 403. Archive results and reset before retrying.")
            record(row)
            time.sleep(.65)
    elif cmd=='ready':
        for i in range(1,7):
            r=ask('warranty','baseline','persistent')
            print('Probe',i,'HTTP',r['status'],r.get('reason','-'),flush=True)
            if r.get('reason')!='Simulated503':
                sys.exit('Check permissions or wait for propagation. No model call required.')
            time.sleep(.7)
        print('All probes reached Lambda. No tokens used.')
    elif cmd=='burst':
        with futures.ThreadPoolExecutor(12) as pool:
            for r in pool.map(ask,['delivery']*12):record(r)
    elif cmd in ('once','fail','bypass','recover','control'):
        fault={'once':'once','fail':'persistent','control':'persistent'}.get(cmd,'none')
        record(ask('warranty','baseline' if cmd=='control' else 'protected',fault))
    elif cmd=='reset':
        for item in table.scan(ConsistentRead=True)['Items']:
            table.delete_item(Key={'pk':item['pk']})
        print('Removed test cache and circuit state. Local measurements retained.')
    else:sys.exit('Unknown command')
