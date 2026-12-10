/* Editable submission decks: 5-slide solution and 3-slide scalability approach.
 * npm install --no-save pptxgenjs lucide sharp
 * node scripts/build_submission.cjs
 * PDF: soffice --headless --convert-to pdf deliverables/submission/*.pptx
 */
const pptxgen = require(process.env.PPTXGENJS_MODULE || 'pptxgenjs');
const sharp = require('sharp');
const { icons } = require('lucide');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const dir = path.join(root, 'deliverables/submission');
fs.mkdirSync(dir, {recursive:true});
const AUTHOR = 'Konda Bhanu Sai Akhil';
const FONT = 'Calibri';
const K = {deep:'0E3B36',teal:'0F8B76',gold:'E8A53A',ink:'1F2A2E',muted:'5B6B6F',tint:'EAF5F1',line:'D6E3DF',white:'FFFFFF',sand:'FCF3E3',pale:'BADBD2'};
const cost = (() => {
  const attempts=500000, connectRate=.7, conversion=.25, connected=attempts*connectRate, unanswered=attempts-connected;
  const windowS=8*3600, connectedS=120, unansweredS=30, headroom=1.3, turns=8, requestsPerTurn=2.1;
  const channelSeconds=connected*connectedS+unanswered*unansweredS;
  const stt=connected*45/60*.49, llm=connected*(100000/1e6*10+3000/1e6*25);
  const telephony=channelSeconds/60*.5, tts=connected*16*.02;
  const total=stt+llm+telephony+tts, orders=connected*conversion;
  const handoverRate=.1, handoverMinutes=3, humanMinuteRate=2;
  const handovers=connected*handoverRate, productiveSupportMinutes=handovers*handoverMinutes;
  const humanAssistance=productiveSupportMinutes*humanMinuteRate, assistedTotal=total+humanAssistance;
  return {attempts,connectRate,conversion,connected,unanswered,windowS,connectedS,unansweredS,headroom,turns,requestsPerTurn,
    channels:channelSeconds/windowS*headroom,llmRps:connected*turns*requestsPerTurn/windowS*headroom,
    attemptsPerSec:attempts/windowS,stt,llm,telephony,tts,total,orders,perAttempt:total/attempts,perOrder:total/orders,
    handoverRate,handoverMinutes,humanMinuteRate,handovers,productiveSupportMinutes,humanAssistance,assistedTotal,
    humanPerAttempt:humanAssistance/attempts,assistedPerAttempt:assistedTotal/attempts,assistedPerOrder:assistedTotal/orders};
})();
const inr=v=>Math.round(v).toLocaleString('en-IN');
const money=v=>'₹'+v.toFixed(2);
const round4=v=>Math.round((v+Number.EPSILON)*10000)/10000;

function text(s, value, x,y,w,h, opts={}) {
  s.addText(value,{x,y,w,h,fontFace:FONT,fontSize:14,color:K.ink,margin:0,valign:'top',breakLine:false,...opts});
}
function box(s,x,y,w,h,fill=K.white,line=K.line) {
  s.addShape('roundRect',{x,y,w,h,rectRadius:.08,fill:{color:fill},line:{color:line,width:.7},radius:.08});
}
async function badge(s,name,x,y,color=K.teal,bg=K.tint,d=.48) {
  s.addShape('ellipse',{x,y,w:d,h:d,fill:{color:bg},line:{color:bg}});
  const nodes=icons[name]; if(!nodes)throw new Error('Unknown icon '+name);
  const body=nodes.map(([tag,attrs])=>`<${tag} ${Object.entries(attrs).map(([k,v])=>`${k}="${v}"`).join(' ')}/>`).join('');
  const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 24 24" fill="none" stroke="#${color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
  const data='image/png;base64,'+(await sharp(Buffer.from(svg)).png().toBuffer()).toString('base64');
  s.addImage({data,x:x+.105,y:y+.105,w:d-.21,h:d-.21});
}
function deck(title){
  const p=new pptxgen();p.layout='LAYOUT_WIDE';p.author=AUTHOR;p.company=AUTHOR;p.title=title;p.subject='Marico General Trade telecalling';p.lang='en-IN';
  p.theme={headFontFace:FONT,bodyFontFace:FONT,lang:'en-IN'};
  return p;
}
function slide(p,kicker,title,subtitle){
  const s=p.addSlide();s.background={color:K.white};
  text(s,kicker.toUpperCase(),.6,.35,11,.24,{fontSize:10.5,bold:true,charSpacing:1.5,color:K.teal});
  text(s,title,.6,.83,12.1,.58,{fontSize:27,bold:true,color:K.deep});
  if(subtitle)text(s,subtitle,.6,1.48,12.1,.5,{fontSize:13.5,color:K.muted});
  s.addShape('line',{x:.6,y:7.03,w:12.1,h:0,line:{color:K.line,width:.6}});
  text(s,AUTHOR,.6,7.14,6,.2,{fontSize:9.5,color:K.muted});
  text(s,String(p._slides.length),12.2,7.14,.5,.2,{fontSize:9.5,color:K.muted,align:'right'});
  return s;
}
function label(s,value,x,y,w=11){text(s,value.toUpperCase(),x,y,w,.25,{fontSize:10.5,bold:true,color:K.teal,charSpacing:.7});}
function arrow(s,x,y,w=.28,h=.23){s.addShape('rightArrow',{x,y,w,h,fill:{color:K.gold},line:{color:K.gold}});}
function pill(s,value,x,y,w,fill=K.tint,color=K.deep){box(s,x,y,w,.42,fill,fill);text(s,value,x+.12,y+.07,w-.24,.26,{fontSize:11.5,bold:true,color});}
async function finish(p,file){const out=path.join(dir,file);await p.writeFile({fileName:out});return out;}

async function solutionDeck(){
  const p=deck('AI-powered General Trade telecalling: solution architecture');
  let s=slide(p,'Solution / Business approach','Personalised replenishment for General Trade',
    'A multilingual voice sales agent that turns retailer conversations into stock-validated, explicitly confirmed orders.');
  const decisions=[
    ['Phone','Retailer reach','Prioritise overdue outlets and respect their calling preferences.'],
    ['Languages','Relevant conversations','Use purchase history, local language and current distributor stock.'],
    ['Receipt','Reliable order capture','Keep quantities, billing and final consent under business-rule control.'],
  ];
  for(let i=0;i<decisions.length;i++){
    const [ic,head,body]=decisions[i],y=2.18+i*1.19;
    box(s,.6,y,6.1,1.04);await badge(s,ic,.79,y+.19);
    text(s,head,1.46,y+.14,4.9,.31,{fontSize:16,bold:true,color:K.deep});
    text(s,body,1.46,y+.51,4.8,.44,{fontSize:13});
  }
  box(s,7.04,2.18,5.69,3.42,K.deep,K.deep);
  text(s,'The operating model',7.3,2.41,5.1,.36,{fontSize:18,bold:true,color:K.white});
  const flow=[['01','Prepare','Outlet history, preferences and stock'],['02','Converse','Replenishment, questions and one relevant offer'],['03','Commit','Read back, obtain consent and save the order']];
  flow.forEach(([n,h,b],i)=>{const y=3.03+i*.76;text(s,n,7.3,y,.48,.4,{fontSize:21,bold:true,color:K.gold});text(s,h,7.95,y,4.4,.28,{fontSize:14.5,bold:true,color:K.white});text(s,b,7.95,y+.32,4.4,.33,{fontSize:12.5,color:'D5E9E2'});});
  label(s,'Business value to measure during rollout',.6,6.02);
  const measures=['Outlet reach + calls/hour','Orders per connected call','Order value + SKUs/outlet','Cost per confirmed order'];
  measures.forEach((v,i)=>pill(s,v,.6+i*3.08,6.43,2.87));
  s.addNotes('The challenge is a General Trade sales workflow: deciding whom to call, understanding the retailer, checking stock and producing a usable order. The prototype simulates the outbound call in a browser. The measures are rollout KPIs, not claimed business improvements.');

  s=slide(p,'Solution / Recommendation logic','Business decisions grounded in retailer data',
    'Recommendations start from the retailer’s buying pattern; the retailer remains in control of the order.');
  const rows=[
    ['When to call','Exclude do-not-call outlets and respect preferred hours. Rank eligible outlets by overdue ratio, segment and monthly sales.'],
    ['What to recommend','Read back two or three relevant past purchases with their actual recency. Keep pack variants together when a brand is requested.'],
    ['How much to suggest','Use 60% of the last quantity + 40% of the monthly average, rounded to units, subject to MOQ and distributor stock.'],
    ['When to cross-sell','After requested items are settled, offer one relevant item from purchase history, a recorded opportunity or a pack-value comparison.'],
    ['When to hand over','Log complaints and unresolved requests for the sales team. Offer a callback when busy; honour refusals and opt-outs.'],
  ];
  rows.forEach(([head,body],i)=>{const y=2.18+i*.85;box(s,.6,y,8.0,.72,i%2?K.white:K.tint);text(s,head,.78,y+.12,1.65,.46,{fontSize:13,bold:true,color:K.deep});text(s,body,2.6,y+.11,5.78,.5,{fontSize:12.2});});
  box(s,8.88,2.18,3.85,4.13,K.sand,'EEDAB5');
  text(s,'Order safeguards',9.1,2.4,3.35,.38,{fontSize:17,bold:true,color:K.deep});
  const controls=[['Product + pack','Match the catalogue SKU; clarify ambiguous names.'],['Quantity + unit','Apply explicit edits. Ask what a box contains when conversion is unknown.'],['Stock + price','Use the assigned distributor and billing price; never promise extra discounts.'],['Final consent','Read back the current draft and obtain an explicit confirmation.']];
  controls.forEach(([h,b],i)=>{const y=3.02+i*.74;text(s,h,9.1,y,3.3,.27,{fontSize:12.5,bold:true,color:K.deep});text(s,b,9.1,y+.29,3.3,.4,{fontSize:11.5});});
  s.addNotes('Urgency = days since last order / preferred purchase frequency × segment weight × log10(monthly sales). Suggested quantity = max(MOQ, round(0.6 × last order + 0.4 × monthly average)), capped at assigned-distributor stock. Quantities remain suggestions until accepted. An unavailable requested line can be replaced only with explicit retailer agreement.');

  s=slide(p,'Solution / Architecture and technology choices','Conversation intelligence with controlled order execution',
    'The model proposes a structured turn plan. Deterministic tools validate each action before it changes the order.');
  const stages=[
    ['Mic','Speech input','Sarvam Saaras v4','Code-mixed speech and language detection'],
    ['Brain','Turn interpretation','Sarvam 105B','Intent, SKU references, count evidence and follow-ups'],
    ['Settings','Business tools','Python + FastAPI','Catalogue, stock, unit arithmetic and consent rules'],
    ['MessageCircle','Grounded response','Shared turn schema','Explain validated results in the active language'],
    ['Volume2','Speech output','Edge + IndicF5','English voice and 11 Indian-language voice routes'],
  ];
  const w=2.2,g=.28;
  for(let i=0;i<stages.length;i++){
    const [ic,h,tech,b]=stages[i],x=.6+i*(w+g),hot=i===2;
    box(s,x,2.2,w,2.53,hot?K.teal:K.white,hot?K.teal:K.line);await badge(s,ic,x+.17,2.38,hot?K.teal:K.white,hot?K.white:K.teal);
    text(s,h,x+.17,3.03,w-.34,.34,{fontSize:14,bold:true,color:hot?K.white:K.deep});
    text(s,tech,x+.17,3.49,w-.34,.32,{fontSize:11.5,bold:true,color:hot?'D5EEE7':K.teal});
    text(s,b,x+.17,3.95,w-.34,.62,{fontSize:11.5,color:hot?K.white:K.ink});
    if(i<4)arrow(s,x+w+.025,3.23,.23,.23);
  }
  const choices=[
    ['Data foundation','Excel supplies outlet, SKU, purchase and stock data. SQLite stores drafts, records and stock changes together.'],
    ['Why this split','The model handles varied phrasing; shared tools own prices, quantities and commitments across languages.'],
    ['Integration boundary','JSON order and CRM records are available now. Telephony, distributor OMS and CRM APIs are production adapters.'],
  ];
  choices.forEach(([h,b],i)=>{const x=.6+i*4.14;box(s,x,5.03,3.83,1.66,K.tint,K.tint);text(s,h,x+.18,5.21,3.45,.31,{fontSize:14,bold:true,color:K.deep});text(s,b,x+.18,5.65,3.45,.83,{fontSize:12});});
  s.addNotes('Default LLM and STT are Sarvam; configured Groq, Gemini and OpenRouter providers are fallbacks, with a deterministic last resort. Responses are rendered from validated facts and checked, but ASR and model errors can still require clarification. Native script, canonical product labels and protected numeric facts are shared across language routes. The local app has no live PSTN dialler or external distributor submission.');

  s=slide(p,'Solution / Continuity and exception handling','Preserve the conversation; require fresh order consent',
    'Saved context lets retailers continue without repeating the order, reducing frustration and repeated processing while preserving fresh consent.');
  const states=['Verify retailer','Build draft','Read back','Confirm order'];
  states.forEach((v,i)=>{const x=.6+i*3.12;box(s,x,2.18,2.74,.62,i===3?K.teal:K.tint,i===3?K.teal:K.tint);text(s,v,x+.12,2.35,2.5,.28,{fontSize:14,bold:true,align:'center',color:i===3?K.white:K.deep});if(i<3)arrow(s,x+2.81,2.36,.23,.22);});
  box(s,.6,3.17,5.9,3.49,K.deep,K.deep);
  text(s,'Dropped-call recovery',.85,3.4,5.35,.38,{fontSize:18,bold:true,color:K.white});
  const recovery=[['Save the draft','Keep items, counts, pending questions and language so the retailer does not start over.'],['Resume within 30 minutes','Recheck the speaker’s identity before disclosing the saved draft.'],['Review before placing','Restore the draft, revalidate changes and obtain a fresh complete readback and confirmation.']];
  recovery.forEach(([h,b],i)=>{const y=4.04+i*.78;text(s,h,.85,y,5.2,.29,{fontSize:13.5,bold:true,color:K.gold});text(s,b,.85,y+.33,5.2,.41,{fontSize:12,color:'DFEEE8'});});
  const cases=[
    ['Voice interruption','Stop playback. An unfinished readback never counts as delivered.'],
    ['Item correction','Apply the edit, advance the cart version and invalidate earlier consent.'],
    ['Prior-order complaint','Log the issue, preserve today’s draft and ask whether to continue or pause.'],
    ['Busy or unreachable','Schedule a callback in the preferred window; honour opt-outs.'],
    ['Retry or provider failure','Serialize turns; reuse request IDs and cached results to avoid repeated actions.'],
  ];
  cases.forEach(([h,b],i)=>{const y=3.17+i*.71;box(s,6.83,y,5.9,.59,i%2?K.white:K.tint);text(s,h,7.02,y+.09,1.8,.4,{fontSize:12.2,bold:true,color:K.deep});text(s,b,8.95,y+.08,3.58,.45,{fontSize:11.5});});
  s.addNotes('Recovery is an implemented local session feature, with a 30-minute TTL. A new speaker is verified before disclosure; expired sessions start fresh. Calls deliberately closed or confirmed are not resumable dropped drafts. Readback delivery tracks audio completion, cart version and readback identity. Persistence commits order records, inventory and session data together; request IDs cache retried HTTP results. Production telephony requires disconnect events and shared session storage to use the same state transitions. Retaining item counts, pending questions and language avoids asking the retailer to reconstruct an order after a dropped call. This reduces repetition and frustration and can avoid repeat call minutes, speech recognition, model interpretation and synthesized speech. Recovery still consumes call time, model tokens and fresh readback speech; it is not free. Measure resume success, repeated minutes, order abandonment and cost per recovered order in the pilot before claiming savings.');

  s=slide(p,'Solution / Delivery and next steps','From a retailer conversation to distributor-ready records',
    'The prototype completes the local order workflow; production rollout adds telephony and enterprise system connections.');
  box(s,.6,2.18,5.85,4.47,K.deep,K.deep);
  text(s,'Structured order',.85,2.41,5.35,.36,{fontSize:18,bold:true,color:K.white});
  const record=[['Retailer / distributor','R003 / D001'],['Items','P009 × 13   ·   P010 × 8\nP006 × 12   ·   P015 × 12'],['Order value','₹8,344 at distributor billing prices'],['Status','CONFIRMED'],['Consent evidence','Retailer confirmation + current draft version']];
  record.forEach(([h,b],i)=>{const y=3.03+i*.63;text(s,h,.85,y,1.8,.28,{fontSize:11.5,color:K.pale});text(s,b,2.7,y,3.45,.48,{fontSize:12.5,bold:i===3,color:i===3?K.gold:K.white});});
  text(s,'Stock and the order record commit in one local transaction.',.85,6.13,5.25,.4,{fontSize:11.5,color:'D5E9E2'});
  const deliveries=[
    ['Available in the prototype','Browser voice conversation, language switching, history-based replenishment, stock checks, draft editing and explicit confirmation.'],
    ['Operational follow-through','Dropped-call resume, callbacks, complaint tickets, opt-out records and provider-cost telemetry remain linked to the retailer.'],
    ['Production integrations','Approved telephony and consent flow; distributor catalogue, live stock and OMS acknowledgement; CRM handovers and access controls.'],
    ['Business rollout','Start with one state and two languages. Compare outlet reach, conversion, order value, assortment and unit economics before expanding.'],
  ];
  deliveries.forEach(([h,b],i)=>{const y=2.18+i*1.14;box(s,6.78,y,5.95,1.0,i%2?K.white:K.tint);text(s,h,6.98,y+.13,5.55,.3,{fontSize:14,bold:true,color:K.deep});text(s,b,6.98,y+.5,5.55,.42,{fontSize:12});});
  s.addNotes('Illustrative order arithmetic from the supplied catalogue: P009 13×152=1,976; P010 8×280=2,240; P006 12×168=2,016; P015 12×176=2,112; total ₹8,344. The record is a concrete output format, not a claimed sales uplift. Local JSON/SQLite persistence is implemented. Live distributor API acceptance, CRM delivery and telephone routing are production work.');
  return finish(p,'Solution.pptx');
}

async function scaleDeck(){
  const p=deck('General Trade telecalling: scalability approach');
  let s=slide(p,'Scalability / Production architecture','Design for 5 lakh call attempts a day',
    'Partition calling by region, language and distributor; scale conversation workers independently from order processing.');
  const stats=[['5,00,000','attempts per 8-hour day'],[cost.attemptsPerSec.toFixed(1),'new attempts per second'],['~'+inr(Math.round(cost.channels/100)*100),'concurrent channels, 30% spare'],['~'+Math.round(cost.llmRps),'model requests per second']];
  stats.forEach(([v,l],i)=>{const x=.6+i*3.08;box(s,x,2.17,2.87,1.03,K.tint,K.tint);text(s,v,x+.16,2.3,2.55,.44,{fontSize:25,bold:true,color:K.deep});text(s,l,x+.16,2.84,2.55,.24,{fontSize:11.2});});
  text(s,'Sizing assumptions: 70% connect · 120s connected / 30s unanswered · 8 replies per connected call · 30% headroom',.6,3.27,12.1,.2,{fontSize:10.5,color:K.muted});
  const services=[['CalendarCheck','Plan and queue','Eligibility, regional windows, pacing and callbacks'],['Phone','Telephony','Regional numbers, consent and disconnect events'],['Server','Session workers','Durable session state; one active owner per call'],['Brain','AI services','Speech, model and voice pools with reserved capacity'],['Receipt','Order service','Atomic stock control, idempotency and OMS delivery']];
  for(let i=0;i<services.length;i++){
    const [ic,h,b]=services[i],x=.6+i*2.48;box(s,x,3.52,2.2,2.1);await badge(s,ic,x+.17,3.7);
    text(s,h,x+.17,4.34,1.9,.31,{fontSize:14,bold:true,color:K.deep});text(s,b,x+.17,4.86,1.86,.6,{fontSize:11.8});if(i<4)arrow(s,x+2.23,4.49,.23,.22);
  }
  box(s,.6,5.94,12.1,.76,K.deep,K.deep);
  text(s,'Shared production backbone',.83,6.08,2.55,.43,{fontSize:12.5,bold:true,color:K.gold});
  text(s,'PostgreSQL for orders, stock and drafts · Redis session leases · OMS/CRM queue · request idempotency, bounded retries and monitoring',3.53,6.08,8.92,.45,{fontSize:12.2,color:K.white});
  s.addNotes('Proposed production architecture, not a load claim. Assumptions: 70% connect, 120 seconds per connected call, 30 seconds per unanswered attempt, 8 retailer replies per connected call, 2.1 model requests per reply and 30% capacity headroom. Channels = (350,000×120 +150,000×30)/28,800×1.3 = '+cost.channels.toFixed(1)+'. LLM requests/sec =350,000×8×2.1/28,800×1.3 ='+cost.llmRps.toFixed(2)+'. Also reserve STT concurrency, voice GPU-seconds and provider token throughput. Regional peaks require separate capacity planning. Shared durable draft context lets another worker resume without re-collecting all order details. Request idempotency and bounded retries limit duplicated processing; they do not make resumed model calls free. Track resume success and repeated minutes by language and distributor. Multi-region recovery needs a durable event queue, fencing/leases for session ownership, idempotency keys and an outbox for enterprise API delivery.');

  s=slide(p,'Scalability / Rollout and operating model','Expand only when regional operations are ready',
    'A phased rollout aligns language quality, distributor integration and sales-team ownership before increasing daily reach.');
  const phases=[
    ['01  State pilot','Months 1 to 3','1 state · 2 languages\n3 distributors · ~5,000 outlets','Connect pilot OMS and CRM. Review native-language calls and compare with a human-calling cohort.','Order accuracy ≥99%\nNo unconsented order placement\nConversion at least matches baseline'],
    ['02  Regional scale','Months 4 to 6','4 states · 6 languages\n~50,000 attempts a day','Standardise distributor onboarding. Autoscale workers with saved session context, idempotent requests and bounded retries.','p95 reply latency <2.5 seconds\nHuman handovers ≤10%\nTrack resume success and repeat minutes'],
    ['03  National rollout','Months 7 to 12','12 languages\n5 lakh attempts a day','Add regional failover and reserved provider capacity. Roll out model changes gradually with a rollback path.','Distributor acceptance ≥99.5%\nPeak-hour recovery targets met\nOpt-outs and complaints controlled'],
  ];
  for(let i=0;i<phases.length;i++){
    const [h,when,scope,build,gate]=phases[i],x=.6+i*4.14;box(s,x,2.18,3.83,3.87);
    box(s,x,2.18,3.83,.63,i===2?K.deep:K.teal,i===2?K.deep:K.teal);
    text(s,h,x+.18,2.35,3.46,.29,{fontSize:15,bold:true,color:K.white});text(s,when,x+.18,2.98,3.45,.26,{fontSize:11.8,color:K.teal,bold:true});
    text(s,scope,x+.18,3.4,3.45,.6,{fontSize:14,bold:true,color:K.deep});text(s,build,x+.18,4.17,3.45,.68,{fontSize:12});
    box(s,x+.14,5.02,3.55,.88,K.sand,K.sand);text(s,gate,x+.27,5.16,3.27,.65,{fontSize:11.2});
  }
  const kits=[['Language','Voice, brand lexicon and native-speaker review'],['Distributor','SKU mapping, stock feed and order reconciliation'],['Operations','Consent, opt-outs, CRM ownership and incident response']];
  kits.forEach(([h,b],i)=>{const x=.6+i*4.14;text(s,h,x,6.3,1.05,.25,{fontSize:12,bold:true,color:K.teal});text(s,b,x+1.13,6.3,2.7,.52,{fontSize:11.2});});
  s.addNotes('All stage gates are proposed operational targets; no achieved deployment or commercial result is claimed. Timeframes are planning assumptions, conditional on regional language readiness, telephony procurement and distributor API access. Production policies must implement the applicable telecom, privacy, recording and consent requirements with legal review. Pilot success should be assessed using connected-call conversion, range per retailer, order value, complaint rate, cost per confirmed order and human handover rate.');

  s=slide(p,'Scalability / Unit economics','Production economics at 5 lakh daily call attempts',
    'Illustrative calling and human-assistance scenario. Cost per confirmed order depends on conversion.');
  const running=[
    ['Speech recognition + model',(cost.stt+cost.llm)/cost.attempts,'API usage for retailer speech and conversation'],
    ['Voice generation',cost.tts/cost.attempts,'Estimated speech-server processing'],
    ['Phone lines',cost.telephony/cost.attempts,'₹0.50/minute for occupied channels, including unanswered attempts'],
    ['Human assistance',cost.humanPerAttempt,'Illustrative support for complex or escalated calls'],
  ];
  box(s,.6,2.18,7.34,3.18);
  label(s,'Estimated cost per call attempt',.82,2.4,6.9);
  running.forEach(([h,v,b],i)=>{const y=2.89+i*.59;text(s,h,.82,y,4.7,.27,{fontSize:13,bold:true,color:K.deep});text(s,money(v),6.24,y,1.45,.35,{fontSize:20,bold:true,color:K.teal,align:'right'});text(s,b,.82,y+.29,6.0,.25,{fontSize:10.8,color:K.muted});});
  box(s,.6,5.55,7.34,1.1,K.deep,K.deep);
  text(s,'Calling + human assistance',.83,5.75,4.7,.31,{fontSize:16,bold:true,color:K.white});
  text(s,money(cost.assistedPerAttempt),5.83,5.69,1.85,.5,{fontSize:29,bold:true,color:K.gold,align:'right'});
  text(s,'Automation '+money(cost.perAttempt)+' + assistance '+money(cost.humanPerAttempt)+' per attempt',.83,6.19,6.6,.26,{fontSize:12,color:'D5E9E2'});
  box(s,8.27,2.18,4.46,2.08,K.tint,K.tint);
  text(s,'From attempts to confirmed orders',8.49,2.41,4.0,.49,{fontSize:16,bold:true,color:K.deep});
  text(s,'70% connect × 25% place an order\n= 17.5% of attempts become orders',8.49,3.02,4.0,.68,{fontSize:13});
  text(s,'₹'+cost.assistedPerOrder.toFixed(1)+' per confirmed order',8.49,3.83,4.0,.31,{fontSize:16,bold:true,color:K.teal});
  box(s,8.27,4.49,4.46,2.16,K.sand,K.sand);
  text(s,'Human assistance assumption',8.49,4.71,4.0,.53,{fontSize:16,bold:true,color:K.deep});
  text(s,'10% of connected calls\n× 3 support minutes × ₹2/minute\n= '+money(cost.humanPerAttempt)+' per attempted call',8.49,5.37,4.0,.83,{fontSize:13});
  text(s,'Illustrative inputs; validate in the pilot.',8.49,6.31,4.0,.23,{fontSize:10.5,color:K.muted});
  text(s,'Excludes GST, supervision, shared infrastructure/storage and further overheads. API prices: docs.sarvam.ai; phone, voice and assistance inputs are assumptions.',.6,6.79,12.1,.2,{fontSize:9.2,color:K.muted});
  s.addNotes('Illustrative planning model, not a measured fully loaded cost. The automated-calling base is ₹'+cost.perAttempt.toFixed(4)+' per attempt and ₹'+cost.perOrder.toFixed(4)+' per confirmed order. Human assistance assumes 10% of the 350,000 connected calls need 3 minutes of support at ₹2 per productive minute: 35,000 handovers/day ×3 =105,000 productive support minutes/day, or 218.75 eight-hour agent equivalents before breaks and shrinkage. This adds ₹210,000/day, ₹0.42 per attempted call and ₹2.40 per confirmed order. Calling plus assistance is ₹'+cost.assistedTotal.toFixed(0)+'/day, ₹'+round4(cost.assistedPerAttempt).toFixed(4)+'/attempt, and ₹'+cost.assistedPerOrder.toFixed(4)+'/confirmed order. No staffing saving is claimed. Excludes GST, supervision, shared infrastructure and storage, additional transfer charges and other overheads. The ₹2/minute assistance rate and handover demand are scenario assumptions to replace with pilot measurements. Sarvam pricing checked 10 December 2026: https://docs.sarvam.ai/api/getting-started/pricing. Pay-as-you-go STT ₹0.49/minute; Sarvam 105B Conversations ₹10/million input and ₹25/million output tokens. Introductory LLM rates run through end-2026. Voice generation assumes 16 seconds of speech-server GPU processing per connected call at ₹0.02 per second; this is computing time for the generated speech, not 16 seconds added to call duration. Phone lines assume ₹0.50/minute for occupied channels. Per connected call, API usage assumes 45 seconds of retailer speech, 100,000 input tokens and 3,000 output tokens. Browser API estimates omit hosted voice, phone lines and human assistance. Saved draft context can reduce repeated order collection and processing, but recovery still uses call time, tokens and fresh speech; quantify avoided work in the pilot.');
  return finish(p,'Scalability.pptx');
}

async function main(){
  const a=await solutionDeck(),b=await scaleDeck();
  const facts={solution_slides:5,scalability_slides:3,author:AUTHOR,voice_routing:'English Edge; 11 Indian languages IndicF5',scale:'500,000 attempts/day',recovery_strategy:{local_resume_ttl_minutes:30,production_proposal:'durable session state across workers, idempotent requests and bounded retries',pilot_metrics:['resume success','repeated call minutes','order abandonment','cost per recovered order'],savings_quantified:false},
    assumptions:{connect_rate:cost.connectRate,connected_call_conversion:cost.conversion,window_seconds:cost.windowS,connected_call_seconds:cost.connectedS,unanswered_attempt_seconds:cost.unansweredS,headroom:cost.headroom,input_tokens_per_connected_call:100000,output_tokens_per_connected_call:3000,llm_requests_per_reply:cost.requestsPerTurn,telephony_inr_per_minute:.5,gpu_inr_per_second:.02,gpu_processing_seconds_per_connected_call:16,excludes:['GST','supervision','shared infrastructure/storage','additional transfer charges','other overheads']},
    cost_model:{scope:'automated calling only',excludes:['human assistance','GST','supervision','shared infrastructure/storage','additional transfer charges','other overheads'],connected_calls:cost.connected,unanswered_calls:cost.unanswered,window_seconds:cost.windowS,channels_with_headroom:Math.round(cost.channels),llm_rps_with_headroom:+cost.llmRps.toFixed(2),stt_inr:Math.round(cost.stt),llm_inr:Math.round(cost.llm),telephony_inr:Math.round(cost.telephony),tts_inr:Math.round(cost.tts),total_inr:Math.round(cost.total),confirmed_orders_assumed:cost.orders,cost_per_order_inr:+cost.perOrder.toFixed(4),cost_per_attempt_inr:+cost.perAttempt.toFixed(4)},
    human_assistance_scenario:{measured:false,share_of_connected_calls:cost.handoverRate,minutes_per_handover:cost.handoverMinutes,cost_inr_per_productive_minute:cost.humanMinuteRate,handovers_per_day:cost.handovers,productive_agent_minutes_per_day:cost.productiveSupportMinutes,eight_hour_agent_equivalents_before_breaks_and_shrinkage:cost.productiveSupportMinutes/480,daily_cost_inr:cost.humanAssistance,cost_per_attempt_inr:cost.humanPerAttempt},
    calling_plus_human_assistance:{daily_cost_inr:cost.assistedTotal,cost_per_attempt_inr:round4(cost.assistedPerAttempt),cost_per_confirmed_order_inr:+cost.assistedPerOrder.toFixed(4),excludes:['GST','supervision','shared infrastructure/storage','additional transfer charges','other overheads'],fully_loaded:false},
    measured_prototype:{llm_calls_per_turn:2.1,api_cost_inr_per_call:[.63,1.28],sample_calls:2,excludes:['telephony','hosted GPU']},pricing_source:'https://docs.sarvam.ai/api/getting-started/pricing',production_components_are_proposals:true};
  fs.writeFileSync(path.join(dir,'deck_facts.json'),JSON.stringify(facts,null,2)+'\n');
  console.log('Wrote',a,'and',b);
}
main().catch(e=>{console.error(e);process.exit(1);});
