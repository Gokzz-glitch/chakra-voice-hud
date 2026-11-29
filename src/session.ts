export const cases = [
  { id: "MDU-017", name: "Ravi Kumar", city: "Madurai", history: "The 2025 pathology record says tubular adenoma.", source: "Demo pathology register · 2025" },
  { id: "MDU-024", name: "Anitha Raj", city: "Madurai", history: "No prior pathology record is available for this case.", source: "Demo pathology register · no entry" }
] as const;
export type Frame = { time: number; image: string };
export type Finding = Frame & { site: string; size: number | null; note: string; original: string; corrections: string[] };
export type Session = {
  phase: "Setup" | "Procedure" | "Review" | "Closed"; caseIndex: number; overlay: boolean; history: boolean;
  pending: Finding | null; findings: Finding[]; notes: string[]; pendingNote: string; reply: string; log: { text: string; reply: string }[];
};
export function initial(caseIndex=0): Session {
  return {phase:"Setup",caseIndex,overlay:false,history:false,pending:null,findings:[],notes:[],pendingNote:"",reply:"Ready for setup.",log:[]};
}
const sizeWords: Record<string,number> = {one:1,two:2,three:3,four:4,five:5,six:6,aaru:6,aru:6,chhe:6,che:6,"ஆறு":6,"छह":6,seven:7,eight:8,nine:9,ten:10,eleven:11,twelve:12,thirteen:13,fourteen:14,fifteen:15,sixteen:16,seventeen:17,eighteen:18,nineteen:19,twenty:20};
const scaleWords: Record<string,number> = {hundred:100,thousand:1000,lakh:100000,million:1000000,crore:10000000};
function sizes(words:string) {
  const toks=words.split(" "), nums:number[]=[];
  const val=(w?:string)=>(w && /^\d+(?:\.\d+)?$/.test(w)?Number(w):w?sizeWords[w]:undefined);
  for(let i=0;i<toks.length;i++){
    let n=val(toks[i]);
    if(n===undefined)continue;
    const scale=scaleWords[toks[i+1]??""];
    if(scale){
      n*=scale;i++;
      const hasAnd=toks[i+1]==="and";
      const tail=val(toks[i+(hasAnd?2:1)]);
      if(tail!==undefined && tail<scale){n+=tail;i+=hasAnd?2:1;}
    }
    if(n>0 && n<=100)nums.push(n);
  }
  return [...new Set(nums)];
}
const regions=["ascending colon","descending colon","transverse colon","sigmoid colon","rectum","cecum"];
function siteOf(s:string){return regions.find(v=>s.includes(v))??"";}
function describe(f:Finding){return [f.site, f.size===null?"":f.size+" millimetres",f.note].filter(Boolean).join(", ");}
export function report(s:Session){return [...s.findings.map(describe),...s.notes].join(". ") || "No confirmed findings or notes.";}
function prompt(f:Finding){if(!f.site)return "Which colon region? Say Chakra, site, then the region.";if(f.size===null)return "Please repeat the size. Say Chakra, size, then the number.";return describe(f)+". Say Chakra, confirm finding, or correct the value.";}
export function command(s:Session,raw:string,frame:Frame,uncertain=false):Session{
  const words=raw.toLowerCase().replace(/[^\p{L}\p{M}\p{N}. ]/gu," ").replace(/\.(?!\d)/g," ").replace(/\s+/g," ").trim();
  const match=/^(?:chakra|chakrā|சக்ரா|சக்ர|चक्र|चक्रा)\s+(.+)$/u.exec(words);
  if(!match || s.phase==="Closed")return s;
  const cmd=match[1];
  function say(reply:string,patch:Partial<Session>={}){return {...s,...patch,reply,log:[...s.log.slice(-39),{text:raw,reply}]};}
  if(uncertain && !cmd.startsWith("mark this frame")&&!cmd.startsWith("capture frame"))return say("Unclear command. Please repeat with Chakra.");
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
  if(cmd==="confirm note")return s.pendingNote?say("Note confirmed.",{notes:[...s.notes,s.pendingNote],pendingNote:""}):say("There is no pending note.");
  if(cmd.startsWith("note ")){
    if(s.pending||s.pendingNote)return say("Finish or cancel the pending entry first.");
    const note=raw.replace(/^.*?\bnote\s+/i,"").trim();return say(note+". Say Chakra, confirm note.",{pendingNote:note});
  }
  if(/^(mark this frame|capture frame|bookmark frame)\b/.test(cmd)){
    if(s.pending||s.pendingNote)return say("Finish or cancel the pending entry first.");
    if(!frame.image)return say("Video frame unavailable. Wait until the clip is ready.");
    const found=sizes(cmd);
    const f:Finding={...frame,site:uncertain?"":siteOf(cmd),size:!uncertain&&found.length===1?found[0]:null,note:"",original:raw,corrections:[]};
    return say(found.length>1?"Which size did you mean? Say Chakra, size, then one number.":prompt(f),{pending:f});
  }
  if(s.pending && /^(correct size|size|correct site|site|region)\b/.test(cmd)){
    const f={...s.pending,corrections:[...s.pending.corrections,raw]};
    if(cmd.includes("size")){const n=sizes(cmd);f.size=n.length===1?n[0]:null;}else f.site=siteOf(cmd);
    return say(prompt(f),{pending:f});
  }
  return say("Command unclear. Say Chakra, read back, or repeat the command.");
}
export const demoScript=["Chakra, start procedure","Chakra, overlay on","Chakra, mark this frame, ascending colon, aaru millimetres","Chakra, correct size to sixteen","Chakra, confirm finding","Chakra, pichla report dikhao","Chakra, note biopsy taken","Chakra, confirm note","Chakra, end procedure","Chakra, confirm close"];
export function stamp(t:number){return Math.floor(t/60).toString().padStart(2,"0")+":"+Math.floor(t%60).toString().padStart(2,"0")+"."+Math.floor((t%1)*10);}
