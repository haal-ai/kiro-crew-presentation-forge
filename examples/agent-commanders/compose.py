"""Subject-specific compositions, built using the reusable scene contract."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent
baseline = json.loads((ROOT/'before.json').read_text())
slides=[]
storyboard=[]

def scene(title, surface, composition, relationship, message, contrast):
    s={'layout':'scene','title':title,'surface':surface,'composition':composition,
       'elements':[],'animate':False,'notes':baseline['slides'][len(slides)]['notes']}
    slides.append(s)
    storyboard.append({'slide':len(slides),'message':message,'relationship':relationship,
                       'composition':composition,'focus':title,'adjacent_contrast':contrast})
    return s

def add(s, kind, ident, x, y, w, h, **kw):
    s['elements'].append({'kind':kind,'id':ident,'x':x,'y':y,'w':w,'h':h,**kw})
    return ident

def text(s, ident, x,y,w,h,value,size=28,color='ink',bold=False,**kw):
    return add(s,'text',ident,x,y,w,h,text=value,font_size=size,color=color,bold=bold,**kw)

def rect(s, ident,x,y,w,h,fill='surface',**kw):
    return add(s,'rect',ident,x,y,w,h,fill=fill,**kw)

def node(s,ident,x,y,w,h,value,fill='surface',size=28,color='ink',**kw):
    return add(s,'node',ident,x,y,w,h,text=value,fill=fill,font_size=size,color=color,**kw)

def edge(s,ident,a,b,fs='right',ts='left',**kw):
    s['elements'].append({'kind':'edge','id':ident,'from':a,'to':b,'from_side':fs,'to_side':ts,**kw})

def title(s,value=None):
    text(s,'title',64,42,1152,110,value or s['title'],44,bold=True)

def foot(s,value):
    text(s,'footer',64,620 if s.get('beats') else 630,1140,30,value,17 if s.get('beats') else 18,color='muted')

def beats(s,*items):
    s['beats']=[{'label':'Complete explanation','focus':[]}]+[{'label':label,'focus':ids} for label,ids in items]

s=scene('Agent Commanders','light','editorial-cover','definition',
        'One place to direct and review several AI work sessions.','Open with large type and an asymmetric colour field.')
rect(s,'sidebar',900,0,380,720,'navy')
text(s,'label',64,56,750,40,'A MANAGEMENT PERSPECTIVE',22,color='accent',bold=True)
text(s,'title',64,140,800,245,'Agent\nCommanders',96,bold=True)
text(s,'definition',64,420,750,105,'One place to direct AI work\nand review its results.',38)
text(s,'category',64,568,730,60,'A working term, not an established industry category.',23,color='muted')
text(s,'right-label',940,128,290,45,'THE WORKSPACE',21,color='paper')
text(s,'right-words',940,230,290,230,'Objectives\nSessions\nEvidence',38,color='paper',bold=True)
text(s,'presenter',64,630,790,28,'Owner contributors | 28 October 2026',20,color='muted')

s=scene('From steps to objectives','dark','attention-shift','comparison',
        'The person moves from directing each action to supervising an objective.','Move from an editorial cover to a diagram of responsibility.')
title(s,'The work shifts\nfrom steps to objectives')
text(s,'before-label',64,220,500,44,'CODING ASSISTANCE',23,color='accent',bold=True)
text(s,'after-label',740,220,475,44,'MANAGING OBJECTIVES',23,color='accent',bold=True)
node(s,'person',64,310,190,90,'Person',stroke='line',bold=True,continuity='supervisor')
for i,(ident,label) in enumerate([('research','Research'),('change','Change'),('test','Test')]):
 node(s,ident,360,280+i*100,250,70,label,fill='none',stroke='line',padding=18)
 edge(s,'assign-'+ident,'person',ident)
node(s,'objective',740,300,470,175,'An agreed result\nwith limits and evidence',size=34,stroke='accent',padding=30,bold=True)
text(s,'left-detail',64,590,540,50,'The person directs each action.',26)
text(s,'right-detail',740,540,470,90,'The person follows progress\nand reviews the result.',28)
foot(s,'Potential scope: requirements through maintenance. Adoption is not measured by the paper.')

s=scene('The workspace connects the work','dark','layered-workspace','containment',
        'Sessions, capabilities and retained results need a common operational view.','Expand from one assignment into a full architectural map.')
title(s)
rect(s,'boundary',64,218,1152,390,'none',stroke='line',radius=18)
text(s,'boundary-label',90,236,620,45,'CONCEPTUAL COMMANDER WORKSPACE',23,color='accent',bold=True)
node(s,'user',480,135,320,66,'Person',fill='none',stroke='accent',size=26,continuity='supervisor')
for i,(ident,label) in enumerate([('sessions','Sessions and projects'),('specialists','Specialists'),('capabilities','Tools and applications')]):
 node(s,ident,100+i*380,324,320,84,label,stroke='line',size=27)
for i,(ident,label) in enumerate([('schedules','Schedules and workflows'),('knowledge','Memory and knowledge'),('artifacts','Artifacts and reviews')]):
 node(s,ident,100+i*380,520,320,75,label,fill='none',stroke='line',size=25)
edge(s,'direct','user','specialists','bottom','top')
edge(s,'retain','specialists','knowledge','bottom','top')
edge(s,'execute','sessions','schedules','bottom','top')
edge(s,'deliver','capabilities','artifacts','bottom','top')
beats(s,('Organize the work',['sessions','specialists','capabilities','direct','user']),('Retain state and results',['schedules','knowledge','artifacts','execute','retain','deliver']))
foot(s,'Conceptual relationships. Capability availability varies by product and harness.')

s=scene('A reported defect becomes a reviewable change','light','worked-example','sequence',
        'A bounded task ends with evidence and human acceptance.','Narrow the architecture into one concrete example, with a vertical reading route.')
text(s,'title',64,60,470,200,'A defect\nis reported.',68,bold=True)
text(s,'premise',64,312,430,150,'Define the intended result.\nMake the work inspectable.\nAccept it against evidence.',30)
text(s,'qualification',64,560,430,80,'Illustrative workflow.\nNot a demonstrated product result.',22,color='muted')
items=[('define','01','Define','Defect, scope and acceptance criteria'),('investigate','02','Investigate','Reproduce the problem and inspect code'),('fix','03','Fix and test','A change with test evidence'),('review','04','Review','A person accepts the result')]
for i,(ident,n,label,detail) in enumerate(items):
 y=100+i*135
 add(s,'ellipse',ident+'-number',570,y,62,62,fill='accent')
 text(s,ident+'-n',570,y+15,62,40,n,26,'on_accent',True,align='center')
 text(s,ident,665,y,550,48,label,34,bold=True)
 text(s,ident+'-detail',665,y+53,550,70,detail,24,'muted')
 if i:edge(s,ident+'-link',items[i-1][0]+'-number',ident+'-number','bottom','top',color='line')
foot(s,'Success is an accepted result, not just a worker report.')

s=scene('Parallel work and coordinated work differ','dark','coordination-lanes','dependency',
        'Coordination adds tracked assignments, worker reports and acceptance.','Use two open lanes, with dependencies visible rather than comparison cards.')
title(s,'Several sessions are not yet\na coordinated workflow')
text(s,'parallel-label',64,210,1140,40,'PARALLEL SESSIONS | THE PERSON CONNECTS THE RESULTS',22,'accent',True)
node(s,'parallel-user',64,280,230,70,'Person',stroke='line')
node(s,'parallel-a',540,260,290,70,'Research session',fill='none',stroke='line')
node(s,'parallel-b',900,340,310,70,'Change session',fill='none',stroke='line')
edge(s,'pa','parallel-user','parallel-a')
edge(s,'pb','parallel-user','parallel-b',color='line')
# The second line is explicitly a person-managed handoff, not automatic coordination.
text(s,'parallel-note',64,375,720,40,'The person combines the independent results.',20,'muted')
text(s,'coordinated-label',64,430,1140,40,'COORDINATED WORK | ASSIGNMENTS AND FOLLOW-UP',22,'accent',True)
for ident,x,w,label in [('objective',64,230,'Objective'),('delegation',390,270,'Delegation'),('report',760,210,'Reports'),('acceptance',1060,160,'Review')]:
 node(s,ident,x,505,w,80,label,fill='none',stroke='accent',size=26)
edge(s,'cd','objective','delegation');edge(s,'cr','delegation','report');edge(s,'ca','report','acceptance')
beats(s,('Independent sessions',['parallel-user','parallel-a','parallel-b','pa','pb','parallel-note']),('Tracked dependencies',['objective','delegation','report','acceptance','cd','cr','ca']))
foot(s,'The LLM directs delegation. Agents execute tool requests through the harness.')

s=scene('History, memory and knowledge are different','light','typographic-triptych','distinction',
        'Continuity depends on retaining the right information under clear ownership.','Pause the connected diagrams with a quiet typographic explanation.')
title(s)
for ident,x,heading,detail in [('history',64,'History','What was discussed\nand done'),('memory',465,'Memory','Selected facts, decisions\nand corrections'),('knowledge',865,'Knowledge','Source documents\nwith references')]:
 text(s,ident,x,200,350,80,heading,52,bold=True)
 text(s,ident+'-detail',x,310,350,110,detail,29,'muted')
rect(s,'divider-a',420,180,2,260,'line');rect(s,'divider-b',820,180,2,260,'line')
rect(s,'takeaway-band',0,510,1280,150,'navy')
text(s,'takeaway',64,538,1150,60,'Retaining information does not retrain the model.',37,'paper',True)
text(s,'control',64,603,1140,37,'Inspect ownership, access, correction and deletion.',23,'paper')

s=scene('A result should outlive its conversation','dark','artifact-closeup','artifact-lifecycle',
        'A useful artifact remains reviewable, versioned and reusable.','Change scale to a single document, with an open reading route beside it.')
title(s,'A result should outlive\nits conversation')
for i,(ident,label,detail) in enumerate([('produce','Produce','A usable document or analysis'),('review','Review','Comments and corrections'),('retain','Retain','Versions, sources and a location'),('reuse','Reuse','An input to later work')]):
 y=235+i*95;text(s,ident,64,y,220,52,label,36,bold=True);text(s,ident+'-detail',295,y+7,400,62,detail,24,'muted')
rect(s,'document',810,180,360,425,'paper',radius=3)
text(s,'doc-label',840,216,300,34,'ILLUSTRATIVE ARTIFACT',18,'navy',True)
text(s,'doc-title',840,280,290,90,'Investigation\nreport',36,'navy',True)
rect(s,'doc-rule',840,402,280,3,'line')
text(s,'doc-version',840,430,280,95,'Version history\nSources and test evidence\nReview comments',22,'navy')
foot(s,'Publication is a separate delivery decision with an intended audience.')

s=scene('Ongoing work needs visible supervision','dark','oversight-orbit','feedback',
        'Schedules and execution limits must remain connected to user oversight.','Use a large spatial cycle to make feedback and intervention explicit.')
title(s)
add(s,'ellipse','centre',438,245,405,198,fill='none',stroke='line')
text(s,'centre-text',465,298,352,100,'User stays\nin control',36,bold=True,align='center')
node(s,'request',490,145,300,76,'Request or schedule',fill='none',stroke='accent',size=27,align='center')
node(s,'run',940,310,275,85,'Run within limits',fill='none',stroke='accent',size=27,align='center')
node(s,'observe',490,510,300,80,'Observe the state',fill='none',stroke='accent',size=27,align='center')
node(s,'intervene',64,310,290,85,'Give input or stop',fill='none',stroke='accent',size=27,align='center')
edge(s,'start','request','run','right','top');edge(s,'report','run','observe','bottom','right');edge(s,'attention','observe','intervene','left','bottom');edge(s,'continue','intervene','request','top','left')
beats(s,('Start with limits',['request','start','run']),('Observe actual execution',['run','report','observe']),('Keep intervention available',['observe','attention','intervene','continue','request']))
foot(s,'A local schedule depends on its execution host being available.')

s=scene('Connect company context to usable delivery','light','integration-bridge','transformation',
        'Tools and applications connect sources to reviewable outputs.','Straighten the loop into a wide open input-to-output architecture.')
title(s)
text(s,'inputs-label',64,180,330,45,'COMPANY CONTEXT',23,'accent',True)
node(s,'inputs',64,270,300,175,'Issues\nRepositories\nDocuments',fill='none',size=32,padding=0)
rect(s,'workspace-boundary',455,180,370,340,'surface',stroke='line',radius=16)
text(s,'workspace-label',480,218,320,50,'Workspace',35,bold=True)
node(s,'applications',495,320,290,115,'Tools and\nworkflow views',fill='none',stroke='accent',size=30)
text(s,'outputs-label',920,180,300,45,'REVIEWABLE OUTPUTS',23,'accent',True)
node(s,'outputs',920,270,300,180,'Changes\nTest evidence\nResearch',fill='none',size=32,padding=0)
edge(s,'in','inputs','applications');edge(s,'out','applications','outputs')
text(s,'practical-check',455,545,755,75,'Verify installation, maintainer, permissions\nand dependencies.',28)
foot(s,'An extension that could be built is different from an installed, verified capability.')

s=scene('Execution and model processing are separate','dark','ownership-boundaries','ownership',
        'Locally operated software can still transmit context to an external model.','Expand the pipeline into an ownership map with a visible external boundary.')
title(s,'Local execution does not imply\nlocal model processing')
rect(s,'company-boundary',64,185,750,420,'surface',stroke='line',radius=18)
text(s,'company-label',90,210,680,45,'USER OR COMPANY CONTROLLED EXECUTION',22,'accent',True)
node(s,'local',100,290,270,85,'Local computer',stroke='line',size=28)
node(s,'host',100,480,270,85,'Company host',stroke='line',size=28)
node(s,'local-model',480,385,280,90,'Local model option',fill='none',stroke='line',size=26)
node(s,'external',940,260,275,120,'External\nmodel service',fill='paper',color='navy',size=29,bold=True)
node(s,'remote-model',940,465,275,105,'External\nmodel service',fill='paper',color='navy',size=29,bold=True)
edge(s,'external-path','local','external');edge(s,'host-path','host','remote-model');edge(s,'local-path','local','local-model','bottom','left',color='line')
text(s,'transmission',525,245,260,62,'Selected context\nmay leave the host',22,'muted')
beats(s,('Execution ownership',['company-boundary','company-label','local','host']),('Inspect external processing',['local','host','external','remote-model','external-path','host-path','transmission']),('Check a local model option',['local','local-model','local-path']))
foot(s,'Conceptual options, not product claims. Vendor-hosted agent execution is outside this paper.')

s=scene('Authority has limits','accent','statement-with-conditions','constraints',
        'Permission settings must be backed by effective enforcement.','Use a strong colour field and a sparse statement after the detailed architecture.')
text(s,'title',64,100,610,240,'Authority\nhas limits.',83,bold=True)
text(s,'condition',64,440,580,145,'Verify enforcement on\nthe actual platform\nand harness.',34)
for i,(ident,heading,detail) in enumerate([('access','Access','Files, tools and destinations'),('credentials','Secrets','Credentials and extension trust'),('approval','Approvals','Scope, expiry and revocation'),('audit','Audit','Actions, grants and refusals')]):
 y=115+i*130;text(s,ident,760,y,450,48,heading,35,bold=True);text(s,ident+'-detail',760,y+52,450,60,detail,24,'muted')
foot(s,'A visible setting or a clean credential scan does not prove complete protection.')

s=scene('Evaluate delivery before choosing a product','light','decision-close','decision',
        'A fair pilot uses the same task and acceptance criteria, with control checks.','Close with a quiet decision and a measurement framework, not another icon grid.')
text(s,'title',64,70,600,220,'Test the work.\nThen choose.',72,bold=True)
text(s,'scope',64,340,560,100,'The same bounded task.\nThe same acceptance criteria.',32)
text(s,'candidates-label',760,80,450,50,'CANDIDATES NAMED IN THE PAPER',20,'accent',True)
text(s,'candidates',760,155,450,270,'Kiro Crew\nCognition: Devin Desktop\nAnthropic: Claude Desktop / Code\nOpenAI: ChatGPT desktop / Codex\nCursor: Agents Window\nMicrosoft / GitHub: Copilot app',24)
rect(s,'evaluation-rule',64,490,1152,3,'accent')
for i,(ident,label,detail) in enumerate([('quality','Quality','Accepted output'),('time','Elapsed time','Start to acceptance'),('cost','Total cost','Execution and models'),('effort','Human effort','Guidance and correction')]):
 x=64+i*296;text(s,ident,x,525,275,55,label,31,bold=True);text(s,ident+'-detail',x,590,275,65,detail,22,'muted')
foot(s,'Verify permissions, data paths and recovery. Installed scope only. No ranking established.')

# Restrained metadata keeps the authored compositions in control of hierarchy.
deck={'title':'Agent Commanders','author':'Owner contributors','date':'2026-10-28',
      'meta':{'theme':'custom'},'pptx':{'animate':'none','transition':'fade'},'slides':slides}
(ROOT/'deck.json').write_text(json.dumps(deck,indent=2,ensure_ascii=False)+'\n')
(ROOT/'storyboard.json').write_text(json.dumps(storyboard,indent=2,ensure_ascii=False)+'\n')
print('Saved 12 subject-specific compositions and their storyboard.')
