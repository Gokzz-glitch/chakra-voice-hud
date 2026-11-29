import React,{useEffect,useRef,useState} from "react";
import {createRoot} from "react-dom/client";
import {cases,command,demoScript,initial,stamp,type Frame,type Session} from "./session";
import {armBrowser,armLocal,browserRecognition} from "./voice";
import "./style.css";

type Mode="local"|"browser"|"replay";
type Mic="Off"|"Connecting"|"Listening"|"Stopped";
type Annotations={fps:number;frames:number;size:number;samples:{box:number[]}[]};
const labels:Record<Mode,string>={local:"Local voice",browser:"Browser voice",replay:"Scripted replay"};
const locales:Record<string,string>={"en-IN":"Indian English","ta-IN":"Tamil","hi-IN":"Hindi"};
function App(){
 const [s,setS]=useState(()=>initial()), session=useRef(s);
 const [mode,setMode]=useState<Mode>("local"),[lang,setLang]=useState("en-IN"),[mic,setMic]=useState<Mic>("Off"),[msg,setMsg]=useState(""),[sound,setSound]=useState(true);
 const [voices,setVoices]=useState<SpeechSynthesisVoice[]>([]),[setupNote,setSetupNote]=useState(""),[reviewNote,setReviewNote]=useState(""),[step,setStep]=useState(0),[auto,setAuto]=useState(false),[selected,setSelected]=useState<number|null>(null);
 const [mediaReady,setMediaReady]=useState(false),[mediaError,setMediaError]=useState(""),[playError,setPlayError]=useState(""),[clock,setClock]=useState(0),[ann,setAnn]=useState<Annotations|null>(null);
 const video=useRef<HTMLVideoElement>(null),stopper=useRef<()=>void>(()=>{}),mutedUntil=useRef(0),speaking=useRef(false),onset=useRef<Frame|null>(null),gen=useRef(0),speechSeq=useRef(0);
 const [reading,setReading]=useState(false);
 const audioRef=useRef<HTMLAudioElement|null>(null);
 const opts=useRef({lang,mode,sound});opts.current={lang,mode,sound};
 const [guide,setGuide]=useState(false),[details,setDetails]=useState(false);
 const patient=cases[s.caseIndex];
 useEffect(()=>{let active=true;fetch("/media/annotations.json").then(r=>r.json()).then(x=>{if(active)setAnn(x);}).catch(()=>{if(active)setMediaError("Replay markers could not load. Reload the workspace.");});
 const synth=window.speechSynthesis;function available(){setVoices(synth?.getVoices()||[]);}available();synth?.addEventListener("voiceschanged",available);
 return ()=>{active=false;gen.current++;stopper.current();synth?.cancel();synth?.removeEventListener("voiceschanged",available);};},[]);
 function stopVoice(){gen.current++;stopper.current();stopper.current=()=>{};setMic("Off");}
 function publish(v:Session){session.current=v;setS(v);}
 function silence(){
   speechSeq.current++; window.speechSynthesis?.cancel(); speaking.current=false;setReading(false);
   if(audioRef.current){audioRef.current.pause();audioRef.current=null;}
 }
 async function speak(text:string){
   silence();
   const id=speechSeq.current;
   if(!opts.current.sound)return;
   speaking.current=true;setReading(true);
   const finish=()=>{if(id===speechSeq.current){speaking.current=false;mutedUntil.current=Date.now()+300;setTimeout(()=>{if(id===speechSeq.current)setReading(false);},320);}};
   const fallback=async()=>{
     if(id!==speechSeq.current)return;
     let url="";
     try{
       const res=await fetch("/api/readback",{method:"POST",headers:{"Content-Type":"text/plain;charset=utf-8"},body:text,signal:AbortSignal.timeout(8000)});
       if(!res.ok)throw Error("Read-back unavailable");
       if(id!==speechSeq.current)return;
       url=URL.createObjectURL(await res.blob());
       if(id!==speechSeq.current){URL.revokeObjectURL(url);return;}
       const audio=new Audio(url);audioRef.current=audio;
       const done=()=>{URL.revokeObjectURL(url);finish();};
       audio.onended=done;audio.onpause=done;audio.onerror=done;
       await audio.play();
     }catch{if(url)URL.revokeObjectURL(url);if(id===speechSeq.current)setMsg("Read-back audio unavailable. Staff can check the speaker. Captions remain visible.");finish();}
   };
   const synth=window.speechSynthesis,voice=synth?.getVoices().find(v=>v.lang.startsWith("en"));
   if(!voice){await fallback();return;}
   const u=new SpeechSynthesisUtterance(text);u.lang=voice.lang;u.voice=voice;
   u.onend=finish;u.onerror=()=>{void fallback();};synth.speak(u);
   window.setTimeout(()=>{if(id===speechSeq.current&&!synth.speaking&&!audioRef.current)finish();},Math.max(5000,text.length*160));
 }
 function frame():Frame{
   const el=video.current;if(!el||el.readyState<2)return {time:0,image:""};
   const canvas=document.createElement("canvas");canvas.width=240;canvas.height=240;canvas.getContext("2d")?.drawImage(el,0,0,240,240);
   return {time:el.currentTime,image:canvas.toDataURL("image/jpeg",0.8)};
 }
 function apply(raw:string,uncertain=false){
   const old=session.current;const snap=onset.current??frame();onset.current=null;
   const next=command(old,raw,snap,uncertain);if(old===next)return;
   publish(next);setMsg("");speak(next.reply);
   if(next.phase==="Closed"){stopVoice();setAuto(false);}
 }
 async function arm(){
   if(!mediaReady||!ann){setMsg("Wait for the rehearsal clip and markers to load.");return;}
   stopVoice();const token=gen.current;
   if(mode==="replay"){setStep(0);setMsg("");return;}
   setMic("Connecting");setMsg("");
   try{
     const events={onset:()=>{onset.current=frame();},text:(t:string,u:boolean)=>{if(token===gen.current)apply(t,u);},
       muted:()=>speaking.current||Date.now()<mutedUntil.current,lost:(text:string)=>{if(token===gen.current){setMic("Stopped");setMsg(text);onset.current=null;speak("Listening stopped. Ask staff to reconnect.");}}};
     const close=await(mode==="local"?armLocal(events):armBrowser(lang,events));if(token!==gen.current){close();return;}stopper.current=close;setMic("Listening");setMsg(session.current.phase==="Setup"?"Listening. Say “Chakra, start procedure” when ready.":"Listening again. Say “Chakra, read back” to resume.");
   }catch(e){if(token===gen.current){setMic("Stopped");setMsg(e instanceof Error?e.message:String(e));}}
 }
 useEffect(()=>{const el=video.current;if(!el)return;if(s.phase==="Procedure"){void el.play().then(()=>setPlayError("")).catch(()=>setPlayError("Playback needs a staff gesture. Use Resume video."));}else el.pause();},[s.phase]);
 function replay(){if(step>=demoScript.length||!mediaReady)return;onset.current=frame();apply(demoScript[step]);setStep(step+1);}
 useEffect(()=>{if(!auto||mode!=="replay"||step>=demoScript.length||!mediaReady)return;const h=window.setTimeout(replay,step===0?400:4200);return ()=>clearTimeout(h);},[auto,mode,step,mediaReady]);
 function reset(idx=s.caseIndex){stopVoice();silence();mutedUntil.current=0;onset.current=null;publish(initial(idx));setSetupNote("");setReviewNote("");setMsg("");setStep(0);setAuto(false);setSelected(null);setClock(0);if(video.current)video.current.currentTime=0;}
 function choose(m:Mode){stopVoice();setMode(m);setMsg("");setStep(0);setAuto(false);}
 const active=s.phase==="Procedure",review=s.phase==="Review"||s.phase==="Closed";
 const marker=ann?.samples[Math.floor(clock*(ann?.fps||12))%(ann?.frames||1)]?.box;
 const needsClarification=s.pending&&(!s.pending.site||s.pending.size===null);
 const status=reading?"Speaking":needsClarification?"Needs clarification":mode==="replay"?"Scripted":mic==="Listening"?"Listening":mic==="Connecting"?"Connecting":"Mic off";
 const section=s.phase==="Setup"?"Session setup":active?"Procedure workspace":s.phase==="Closed"?"Case closed":"Case review";
 return <div className="app">
  <header><div className="brand"><img src="/mark.svg" alt=""/><b>CHAKRA</b><span>Voice HUD</span></div><div className="header-right"><span className="indicator"></span>Simulator <button className="help" onClick={()=>setGuide(!guide)} aria-expanded={guide}>Command guide</button></div></header>
  <main><div className="topline"><div><div className="eyebrow">ENDOSCOPY WORKSPACE</div><h1>{section}</h1></div><div className="caseid">Synthetic case <b>{patient.id}</b></div></div>
  <nav aria-label="Procedure stages">{["Setup","Procedure","Review"].map((a,i)=><span className={(s.phase===a||(a==="Review"&&s.phase==="Closed"))?"current":""} key={a}><i>{i+1}</i>{a}</span>)}</nav>
  {guide&&<section className="guide"><h2>Spoken commands</h2><p>Start each command with “Chakra.” Wait for the reply. During the procedure, the circulating nurse handles microphone recovery.</p><ul>{["Start procedure","Overlay on / overlay off","Mark this frame, ascending colon, six millimetres","Correct size to sixteen","Confirm finding","Check prior pathology / pichla report dikhao","Note biopsy taken / confirm note","Read back / cancel","End procedure / confirm close"].map(x=><li key={x}>{x}</li>)}</ul><button onClick={()=>setGuide(false)}>Close guide</button></section>}
  <div className="layout"><div className="left">
   <section className="monitor"><div className="monitor-head"><div><span className="indicator"></span> Endoscopy monitor</div><span>{s.overlay?"Markers on":"Markers off"}</span></div>
   <div className="screen"><div className="scope"><video ref={video} src="/media/rehearsal.mp4" poster="/media/poster.jpg" muted playsInline loop preload="auto" aria-label="Simulated endoscopy replay" onLoadedData={()=>setMediaReady(true)} onError={()=>setMediaError("Clip unavailable. Staff should reload the workspace.")} onTimeUpdate={e=>setClock(e.currentTarget.currentTime)}/>
    {s.overlay&&marker&&<div className="marker" style={{left:marker[0]/3.2+"%",top:marker[1]/3.2+"%",width:(marker[2]-marker[0])/3.2+"%",height:(marker[3]-marker[1])/3.2+"%"}}><span>Demo overlay</span></div>}</div><b className="scope-id">CH / 01</b><span className="sim-label">SIMULATED REPLAY</span></div>
   <div className="transport"><span className="time">{stamp(clock)} <small>/ 00:30.0</small></span><div className="track">{s.overlay&&<><i className="cue" style={{left:"20%"}}/><i className="cue" style={{left:"60%"}}/></>}<b style={{width:(clock/30*100)+"%"}}/></div><span>12 fps</span></div>{s.overlay&&<div className="cues">Reference frames · 00:06.0 and 00:18.0</div>}</section>
   {mediaError&&<p role="alert">{mediaError}</p>}{playError&&<p role="alert">{playError} <button onClick={()=>video.current?.play().then(()=>setPlayError("")).catch(()=>{})}>Resume video</button></p>}
   <section className="reply"><div className="reply-top"><strong>Voice channel</strong><span className="state">{status}</span></div><p role="status" aria-live="polite">{s.log.length?s.reply:msg||"Arm the microphone or choose a scripted replay to begin."}</p>
    {msg&&s.log.length>0&&<p className="notice">{msg}</p>}
    {mode!=="replay"&&mic==="Stopped"&&s.phase!=="Setup"&&s.phase!=="Closed"&&<button onClick={arm}>Reconnect microphone · staff</button>}
    {s.log.length>0&&<details><summary>Transcript ({s.log.length})</summary><ol>{s.log.map((l,i)=><li key={i}><b>{l.text}</b><small>{l.reply}</small></li>)}</ol></details>}</section>
  </div><aside>
  {s.phase==="Setup"&&<section className="panel"><div className="eyebrow">BEFORE THE PROCEDURE</div><h2>Prepare session</h2><p className="intro">Staff select a case and arm the voice channel before the operator begins.</p>
   <label>Demo case<select value={s.caseIndex} onChange={e=>reset(+e.target.value)}>{cases.map((c,i)=><option key={c.id} value={i}>{c.name} · {c.id}</option>)}</select></label>
   <label>Input method<select value={mode} onChange={e=>choose(e.target.value as Mode)}><option value="local">Local voice · demo commands</option><option value="browser" disabled={!browserRecognition()}>Browser voice · regional languages</option><option value="replay">Scripted replay · no microphone</option></select></label>
   {mode==="browser"&&<label>Recognition language<select value={lang} onChange={e=>{stopVoice();setLang(e.target.value);}}>{Object.entries(locales).map(([k,v])=><option value={k} key={k}>{v}</option>)}</select></label>}
   <label className="check"><input type="checkbox" checked={sound} onChange={e=>setSound(e.target.checked)}/> Spoken read-back</label>
   <p className="hint">{mode==="local"?"The local recognizer runs fully offline on this device — free-form Indian English. Start each command with “Chakra.”":mode==="browser"?"Browser speech may use its provider’s online service. Use the synthetic script.":"Commands are simulated. The same case controls process each scripted command."} {sound&&(!voices.some(v=>v.lang.startsWith("en")))?"This host provides the spoken English read-back.":""}</p>
   {mode!=="replay"?<button className="primary" disabled={mic==="Connecting"||mic==="Listening"||!mediaReady} onClick={arm}>{mic==="Listening"?"Listening for start":mic==="Connecting"?"Connecting…":"Arm microphone"}</button>:<button className="primary" disabled={!mediaReady} onClick={()=>setAuto(true)}>Play guided demo</button>}
   {mode==="replay"&&<button className="subtle" disabled={!mediaReady} onClick={replay}>Step through demo</button>}
   {mic==="Listening"&&<button className="subtle" onClick={stopVoice}>Disarm microphone</button>}
   <details><summary>Setup dictation</summary><label>Wispr Flow or typed setup note<textarea maxLength={400} placeholder="Synthetic case notes only" value={setupNote} onChange={e=>setSetupNote(e.target.value)}/></label></details></section>}
  {s.phase!=="Setup"&&<section className="panel"><div className="eyebrow">{patient.id} / {patient.city}</div><h2>{active?"Current finding":"Case report"}</h2>
  {s.pending?<div className="finding"><img src={s.pending.image} alt="Pending original frame"/><div><small>Pending · {stamp(s.pending.time)}</small><h3>{s.pending.site||"Region needed"}</h3><strong>{s.pending.size===null?"Size needed":s.pending.size+" mm"}</strong></div><p>Original words: {s.pending.original}</p></div>:s.pendingNote?<p>Pending note · {s.pendingNote}</p>:active?<p className="intro">Say “Chakra, mark this frame” to start a finding.</p>:<p className="intro">{s.phase==="Closed"?"The synthetic report is locked.":"Read-back is ready. Say “Chakra, confirm close” or “Chakra, cancel.”"}</p>}
  <h3 className="divider">Confirmed findings <b>{s.findings.length}</b></h3>{s.findings.length?s.findings.map((f,i)=><div className="saved" key={i}><button className="thumb" aria-label={"Inspect bookmark "+(i+1)} onClick={()=>setSelected(selected===i?null:i)}><img src={f.image} alt="Original bookmarked frame"/></button><div><strong>{f.site} · {f.size} mm</strong><small>{stamp(f.time)} · confirmed</small></div>{selected===i&&<p>{f.original}<br/>{f.corrections.join(" · ")}</p>}</div>):<small>No confirmed findings yet.</small>}
  {s.notes.map((n,i)=><p key={i}>Note · {n}</p>)}{setupNote&&<p>Setup note · {setupNote}</p>}
  {s.phase==="Closed"&&reviewNote&&<p>Staff review note · {reviewNote}</p>}
  {s.history&&<div className="history"><small>PRIOR PATHOLOGY</small><p>{patient.history}</p><small>{patient.source} · {patient.id}</small></div>}
  {s.phase==="Review"&&<label>Staff review note · Wispr Flow<textarea maxLength={400} value={reviewNote} onChange={e=>setReviewNote(e.target.value)} aria-label="Staff review note"/></label>}{s.phase==="Closed"&&<button className="primary" onClick={()=>reset()}>Set up another case</button>}</section>}
  {mode==="replay"&&s.phase!=="Setup"&&s.phase!=="Closed"&&<section className="panel compact"><h3>Scripted replay</h3><p>{demoScript[step]||"Demo complete"}</p><button onClick={replay}>Next command</button> <button onClick={()=>setAuto(!auto)}>{auto?"Pause replay":"Play remaining"}</button></section>}
  <div className="case-foot"><span>Case context</span><b>{patient.name}</b><small>{patient.city} · synthetic patient</small></div></aside></div>
  <footer><span>CHAKRA · Research simulator</span><button onClick={()=>setDetails(!details)} aria-expanded={details}>Media credit & privacy</button></footer>
  {details&&<section className="guide"><p>Replay derived from <a href="https://commons.wikimedia.org/wiki/File:Polyp.jpeg">Polyp.jpeg</a> by Stephen Holland, M.D., licensed under <a href="https://creativecommons.org/licenses/by/2.5/">CC BY 2.5</a>. CHAKRA animated the still and displays saved annotations. The rehearsal is for fictional cases. Findings and transcripts remain in page memory. Local voice sends short audio segments to this host for recognition and discards them. Browser voice follows the browser provider's speech processing settings.</p></section>}
  </main></div>
}
createRoot(document.getElementById("root")!).render(<App/>);
