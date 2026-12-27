"""Generate CloudFormation JSON without extra dependencies."""
import json
from pathlib import Path


def build(name):
    res = {}
    def add(logical, kind, **kwargs):
        res[logical] = dict(Type='AWS::'+kind, Properties=kwargs)
        return {'Ref':logical}
    def attr(resource, key='Arn'):
        return {'Fn::GetAtt':[resource,key]}
    table = add('State','DynamoDB::Table',TableName=name, BillingMode='PAY_PER_REQUEST',
                AttributeDefinitions=[dict(AttributeName='pk', AttributeType='S')],
                KeySchema=[dict(AttributeName='pk',KeyType='HASH')],
                TimeToLiveSpecification=dict(AttributeName='expires',Enabled=True))
    group = '/aws/lambda/'+name
    add('Logs','Logs::LogGroup',LogGroupName=group,RetentionInDays=1)
    def allow(actions, resources):
        return dict(Effect='Allow', Action=actions, Resource=resources)
    models = []
    for size in ('micro','lite'):
        model = 'amazon.nova-'+size+'-v1:0'
        models.extend([{'Fn::Sub':'arn:aws:bedrock:us-east-1:${AWS::AccountId}:inference-profile/us.'+model},
                       'arn:aws:bedrock:us-*::foundation-model/'+model])
    permissions = [
        allow(['dynamodb:GetItem','dynamodb:PutItem'],attr('State')),
        allow('bedrock:InvokeModel',models),
        allow(['logs:CreateLogStream','logs:PutLogEvents'],attr('Logs')),
        allow(['xray:PutTraceSegments','xray:PutTelemetryRecords'],'*')]
    add('Role','IAM::Role',AssumeRolePolicyDocument=dict(Version='2012-10-17',Statement=[
        dict(Effect='Allow',Principal=dict(Service='lambda.amazonaws.com'),Action='sts:AssumeRole')]),
        Policies=[dict(PolicyName='lab',PolicyDocument=dict(Version='2012-10-17',Statement=permissions))])
    fn = add('Worker','Lambda::Function',FunctionName=name,Runtime='python3.13',Timeout=25,MemorySize=512,
             Role=attr('Role'),Environment=dict(Variables=dict(TABLE=table)),TracingConfig=dict(Mode='Active'),
             Handler='index.handler',Code=dict(ZipFile=Path(__file__).with_name('worker.py').read_text()))
    res['Worker']['DependsOn']='Logs'
    api=add('Api','ApiGateway::RestApi',Name=name,EndpointConfiguration=dict(Types=['REGIONAL']))
    resource=add('Ask','ApiGateway::Resource',RestApiId=api,ParentId=attr('Api','RootResourceId'),PathPart='ask')
    add('Post','ApiGateway::Method',RestApiId=api,ResourceId=resource,HttpMethod='POST',
        AuthorizationType='AWS_IAM',ApiKeyRequired=True,Integration=dict(Type='AWS_PROXY',IntegrationHttpMethod='POST',
        Uri={'Fn::Sub':'arn:aws:apigateway:us-east-1:lambda:path/2015-03-31/functions/${Worker.Arn}/invocations'}))
    add('Permit','Lambda::Permission',Action='lambda:InvokeFunction',FunctionName=fn,Principal='apigateway.amazonaws.com',
        SourceArn={'Fn::Sub':'arn:aws:execute-api:us-east-1:${AWS::AccountId}:${Api}/lab/POST/ask'})
    dep=add('Deployment','ApiGateway::Deployment',RestApiId=api)
    res['Deployment']['DependsOn']='Post'
    stage=add('Stage','ApiGateway::Stage',StageName='lab',DeploymentId=dep,RestApiId=api,TracingEnabled=True)
    plan=add('Plan','ApiGateway::UsagePlan',UsagePlanName=name,ApiStages=[dict(ApiId=api,Stage=stage)],
             Throttle=dict(BurstLimit=3,RateLimit=2))
    key=add('Key','ApiGateway::ApiKey',Name=name,Enabled=True)
    add('Binding','ApiGateway::UsagePlanKey',KeyId=key,KeyType='API_KEY',UsagePlanId=plan)
    add('Alarm','CloudWatch::Alarm',AlarmName=name,Namespace='AWS/ApiGateway',MetricName='4XXError',
        Dimensions=[dict(Name='ApiName',Value=name)],Statistic='Sum',Period=60,EvaluationPeriods=1,
        ComparisonOperator='GreaterThanOrEqualToThreshold',Threshold=1,TreatMissingData='notBreaching')
    widgets=[]
    for i,(title,ns,dimension,metrics,stat) in enumerate([
        ('Requests and errors','ApiGateway','ApiName',['Count','4XXError','5XXError'],'Sum'),
        ('Latency (ms)','ApiGateway','ApiName',['Latency','IntegrationLatency'],'Average'),
        ('Function activity','Lambda','FunctionName',['Invocations','Errors','Throttles'],'Sum'),
        ('State and cache','DynamoDB','TableName',['ConsumedReadCapacityUnits','ConsumedWriteCapacityUnits'],'Sum')]):
        widgets.append(dict(type='metric',x=i%2*12,y=i//2*7,width=12,height=7,properties=dict(
            region='us-east-1',title=title,period=60,stat=stat,
            metrics=[['AWS/'+ns,m,dimension,name] for m in metrics])))
    add('Board','CloudWatch::Dashboard',DashboardName=name,DashboardBody=json.dumps(dict(widgets=widgets)))
    return dict(Resources=res,Outputs={k:dict(Value=v) for k,v in dict(ApiId=api,KeyId=key,PlanId=plan).items()})
