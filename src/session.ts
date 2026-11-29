export const cases = [
  { id: "MDU-017", name: "Ravi Kumar", city: "Madurai", history: "The 2025 pathology record says tubular adenoma.", source: "Demo pathology register · 2025" },
  { id: "MDU-024", name: "Anitha Raj", city: "Madurai", history: "No prior pathology record is available for this case.", source: "Demo pathology register · no entry" }
] as const;
export type Frame = { time: number; image: string; imageHash?: string; captureMode?: string };
export type Finding = Frame & { site: string; size: number | null; note: string; original: string; corrections: string[] };
export type AuditEntry = { seq: number; text: string; reply: string };
export type Session = {
  phase: "Setup" | "Procedure" | "Review" | "Closed"; caseIndex: number; overlay: boolean; history: boolean; patientVerified: boolean;
  pending: Finding | null; findings: Finding[]; notes: string[]; pendingNote: string; reply: string;
  log: { text: string; reply: string }[]; auditLog: AuditEntry[];
};
export function initial(caseIndex=0): Session {
  return {phase:"Setup",caseIndex,overlay:false,history:false,patientVerified:false,pending:null,findings:[],notes:[],pendingNote:"",reply:"Ready for setup.",log:[],auditLog:[]};
}
const onesWords: Record<string,number> = {one:1,two:2,three:3,four:4,five:5,six:6,aaru:6,aru:6,chhe:6,che:6,"ஆறு":6,"छह":6,seven:7,eight:8,nine:9};
const teensWords: Record<string,number> = {ten:10,eleven:11,twelve:12,thirteen:13,fourteen:14,fifteen:15,sixteen:16,seventeen:17,eighteen:18,nineteen:19};
const tensWords: Record<string,number> = {twenty:20,thirty:30,forty:40,fifty:50,sixty:60,seventy:70,eighty:80,ninety:90};
const sizeWords: Record<string,number> = {...onesWords,...teensWords,...tensWords};
const digitWords: Record<string,number> = {zero:0,oh:0,...onesWords};
const scaleWords: Record<string,number> = {hundred:100,thousand:1000,lakh:100000,million:1000000,crore:10000000};
function parseSimple(toks:string[],idx:number):[number,number]|null {
  const w=toks[idx];
  if(!w)return null;
  if(/^\d+(?:\.\d+)?$/.test(w))return [Number(w),1];
  const ten=tensWords[w];
  if(ten!==undefined){
    const one=onesWords[toks[idx+1]??""];
    if(one!==undefined && !scaleWords[toks[idx+2]??""])return [ten+one,2];
    return [ten,1];
  }
  const v=sizeWords[w];
  return v!==undefined?[v,1]:null;
}
function sizes(words:string) {
  const toks=words.split(" "), nums:number[]=[];
  for(let i=0;i<toks.length;i++){
    const tok=toks[i];
    let n:number|undefined;
    let step=1;
    if(tok==="zero"||tok==="oh"){n=0;}
    else {
      const parsed=parseSimple(toks,i);
      if(!parsed)continue;
      [n,step]=parsed;
    }
    if(step>1)i+=step-1;
    const scale=scaleWords[toks[i+1]??""];
    if(scale && n>0){
      n*=scale;i++;
      const hasAnd=toks[i+1]==="and";
      const tail=parseSimple(toks,i+(hasAnd?2:1));
      if(tail && tail[0]<scale){n+=tail[0];i+=(hasAnd?1:0)+tail[1];}
    } else if(Number.isInteger(n) && toks[i+1]==="point") {
      let dec="", j=i+2;
      while(j<toks.length){
        const dt=toks[j];
        if(/^\d$/.test(dt)){dec+=dt;j++;}
        else if(digitWords[dt]!==undefined){dec+=String(digitWords[dt]);j++;}
        else break;
      }
      if(dec){n=Number(`${n}.${dec}`);i=j-1;}
    }
    if(n>0 && n<=100)nums.push(n);
  }
  return [...new Set(nums)];
}
const siteAliases: Record<string,string> = {
  "ascending colon":"ascending colon",
  "descending colon":"descending colon",
  "transverse colon":"transverse colon",
  "sigmoid colon":"sigmoid colon",
  "hepatic flexure":"hepatic flexure",
  "splenic flexure":"splenic flexure",
  "ileocecal valve":"ileocecal valve",
  "ileocaecal valve":"ileocecal valve",
  "terminal ileum":"terminal ileum",
  "rectum":"rectum",
  "cecum":"cecum",
  "caecum":"cecum",
};
const siteRegex=/\b(ascending colon|descending colon|transverse colon|sigmoid colon|hepatic flexure|splenic flexure|ileocecal valve|ileocaecal valve|terminal ileum|rectum|cecum|caecum)\b/g;
function siteOf(s:string){let last="";for(const m of s.matchAll(siteRegex))last=siteAliases[m[1]]??m[1];return last;}
function describe(f:Finding){return [f.site, f.size===null?"":f.size+" millimetres",f.note].filter(Boolean).join(", ");}
export function report(s:Session){return [...s.findings.map(describe),...s.notes].join(". ") || "No confirmed findings or notes.";}
export function exportBundle(s:Session,meta:{setupNote?:string;reviewNote?:string;mode?:string;engine?:string}={}){
  const p=cases[s.caseIndex];
  return {
    resourceType:"Bundle",
    type:"document",
    synthetic:true,
    phase:s.phase,
    patientVerified:s.patientVerified,
    patient:{resourceType:"Patient",id:p.id,name:p.name,city:p.city,priorHistory:p.history,historySource:p.source},
    captureMode:meta.mode||"unknown",
    voiceEngine:meta.engine||"unknown",
    reportText:report(s),
    setupNote:meta.setupNote||"",
    reviewNote:meta.reviewNote||"",
    findings:s.findings.map((f,idx)=>({index:idx+1,site:f.site,sizeMm:f.size,timeSec:f.time,original:f.original,corrections:f.corrections,imageHash:f.imageHash||"",captureMode:f.captureMode||meta.mode||""})),
    notes:[...s.notes],
    transcript:s.auditLog,
  };
}
function prompt(f:Finding){if(!f.site)return "Which colon region? Say Chakra, site, then the region.";if(f.size===null)return "Please repeat the size. Say Chakra, size, then the number.";return describe(f)+". Say Chakra, confirm finding, or correct the value.";}
export function command(s:Session,raw:string,frame:Frame,uncertain=false):Session{
  const words=raw.toLowerCase().replace(/[^\p{L}\p{M}\p{N}. ]/gu," ").replace(/\.(?!\d)/g," ").replace(/\s+/g," ").trim();
  const match=/^(?:chakra|chakrā|சக்ரா|சக்ர|चक्र|चक्रा)\s+(.+)$/u.exec(words);
  if(!match || s.phase==="Closed")return s;
  const cmd=match[1];
  function say(reply:string,patch:Partial<Session>={}){
    return {...s,...patch,reply,log:[...s.log.slice(-39),{text:raw,reply}],auditLog:[...s.auditLog,{seq:s.auditLog.length+1,text:raw,reply}]};
  }
  if(uncertain && !/^(mark this frame|capture frame|bookmark frame)\b/.test(cmd))return say("Unclear command. Please repeat with Chakra.");
  if(/^(verify patient|check patient|patient check|confirm patient)$/.test(cmd)){
    const p=cases[s.caseIndex];
    return say(`Patient ${p.name}, ID ${p.id}, ${p.city}.${s.phase==="Setup"?" Say Chakra, start procedure.":""}`,{patientVerified:true});
  }
  if(s.phase==="Setup")return /^(start procedure|start case)$/.test(cmd)?say("HUD active. Procedure started.",{phase:"Procedure"}):say("Say Chakra, start procedure.");
  if(s.phase==="Review"){
    if(cmd==="confirm close")return say("Case closed.",{phase:"Closed"});
    if(cmd==="cancel"||cmd==="resume procedure")return say("Procedure resumed.",{phase:"Procedure"});
    if(cmd==="read back"||cmd==="review case")return say(report(s)+" Close this demo case?");
    return say("Say Chakra, confirm close, or Chakra, cancel.");
  }
  if(cmd==="cancel"||cmd==="scratch that")return say("Pending entry cancelled.",{pending:null,pendingNote:""});
  if(cmd==="overlay on"||cmd==="overlay off")return say(cmd==="overlay on"?"Demo markers shown.":"Demo markers hidden.",{overlay:cmd==="overlay on"});
  if(/^(check (prior )?(pathology|history)|pichla report dikhao|show history|முந்தைய ரிப்போர்ட்|पिछला रिपोर्ट दिखाओ)$/.test(cmd))return say(cases[s.caseIndex].history,{history:true});
  if(cmd==="hide history")return say("History closed.",{history:false});
  if(cmd==="read back")return say(s.pending?prompt(s.pending):s.pendingNote||report(s));
  if(cmd==="end procedure"||cmd==="review case"){
    if(s.pending||s.pendingNote)return say("A draft is pending. Confirm or cancel it first.");
    return say(report(s)+" Close this demo case?",{phase:"Review"});
  }
  if(cmd==="confirm finding"){
    if(!s.pending)return say("There is no pending finding.");
    if(!s.pending.site||s.pending.size===null)return say(prompt(s.pending));
    return say("Finding confirmed. Original frame saved.",{findings:[...s.findings,s.pending],pending:null});
  }
  if(/^(undo|delete|remove) (last )?finding$/.test(cmd)){
    return s.findings.length?say("Last confirmed finding removed.",{findings:s.findings.slice(0,-1)}):say("There are no confirmed findings to remove.");
  }
  if(/^(edit|reopen) (last )?finding$/.test(cmd)){
    if(s.pending||s.pendingNote)return say("Finish or cancel the pending entry first.");
    if(!s.findings.length)return say("There are no confirmed findings to edit.");
    const last=s.findings[s.findings.length-1];
    return say(prompt(last),{findings:s.findings.slice(0,-1),pending:last});
  }
  if(cmd==="confirm note")return s.pendingNote?say("Note confirmed.",{notes:[...s.notes,s.pendingNote],pendingNote:""}):say("There is no pending note.");
  if(/^(undo|delete|remove) (last )?note$/.test(cmd)){
    return s.notes.length?say("Last confirmed note removed.",{notes:s.notes.slice(0,-1)}):say("There are no confirmed notes to remove.");
  }
  if(/^(edit|reopen) (last )?note$/.test(cmd)){
    if(s.pending||s.pendingNote)return say("Finish or cancel the pending entry first.");
    if(!s.notes.length)return say("There are no confirmed notes to edit.");
    const last=s.notes[s.notes.length-1];
    return say(`${last}. Say Chakra, confirm note.`,{notes:s.notes.slice(0,-1),pendingNote:last});
  }
  if(cmd==="note"||cmd.startsWith("note ")){
    if(s.pending||s.pendingNote)return say("Finish or cancel the pending entry first.");
    const note=raw.replace(/^.*?\bnote\b[\s:,\-–—]*/i,"").trim();
    if(!note||!/[\p{L}\p{N}]/u.test(note))return say("Please repeat the note after Chakra, note.");
    const end=/[.!?]$/.test(note)?"":".";
    return say(`${note}${end} Say Chakra, confirm note.`,{pendingNote:note});
  }
  if(/^(mark this frame|capture frame|bookmark frame)\b/.test(cmd)){
    if(s.pending||s.pendingNote)return say("Finish or cancel the pending entry first.");
    if(!frame.image)return say("Video frame unavailable. Wait until the clip is ready.");
    const found=uncertain?[]:sizes(cmd);
    const f:Finding={...frame,site:uncertain?"":siteOf(cmd),size:!uncertain&&found.length===1?found[0]:null,note:"",original:raw,corrections:[]};
    return say(f.site && found.length>1?"Which size did you mean? Say Chakra, size, then one number.":prompt(f),{pending:f});
  }
  if(s.pending && /^(correct size|size|correct site|site|region)\b/.test(cmd)){
    if(cmd.includes("size")){
      const n=sizes(cmd);
      if(n.length>1)return say("Which size did you mean? Say Chakra, size, then one number.");
      if(n.length===0)return say("Please repeat the size. Say Chakra, size, then the number.");
      const f={...s.pending,size:n[0],corrections:[...s.pending.corrections,raw]};
      return say(prompt(f),{pending:f});
    }
    const nextSite=siteOf(cmd);
    if(!nextSite)return say("Which colon region? Say Chakra, site, then the region.");
    const f={...s.pending,site:nextSite,corrections:[...s.pending.corrections,raw]};
    return say(prompt(f),{pending:f});
  }
  return say("Command unclear. Say Chakra, read back, or repeat the command.");
}
export const demoScript=["Chakra, start procedure","Chakra, overlay on","Chakra, mark this frame, ascending colon, aaru millimetres","Chakra, correct size to sixteen","Chakra, confirm finding","Chakra, pichla report dikhao","Chakra, note biopsy taken","Chakra, confirm note","Chakra, end procedure","Chakra, confirm close"];
export function stamp(t:number){return Math.floor(t/60).toString().padStart(2,"0")+":"+Math.floor(t%60).toString().padStart(2,"0")+"."+Math.floor((t%1)*10);}
