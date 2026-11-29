type Events={onset:()=>void; text:(raw:string,uncertain:boolean)=>void; lost:(message:string)=>void; warn?:(message:string)=>void; muted:()=>boolean};
type RecognitionResult = {isFinal:boolean;length:number;[i:number]:{transcript:string;confidence:number}};
type Recognizer = {lang:string;continuous:boolean;interimResults:boolean;maxAlternatives:number; onresult:((e:{resultIndex:number;results:ArrayLike<RecognitionResult>})=>void)|null; onspeechstart:(()=>void)|null;onerror:((e:{error:string})=>void)|null;onend:(()=>void)|null;onstart:(()=>void)|null;start():void;abort():void};
type RecognitionCtor=new()=>Recognizer;
export function browserRecognition(){const b=window as Window & {SpeechRecognition?:RecognitionCtor;webkitSpeechRecognition?:RecognitionCtor};return b.SpeechRecognition||b.webkitSpeechRecognition;}
export async function armBrowser(lang:string,e:Events):Promise<()=>void>{
  const Ctor=browserRecognition();if(!Ctor)throw Error("Browser speech recognition is unavailable.");
  const rec=new Ctor();let stopped=false,started=false,activeUtterance=false,failStart:(error:Error)=>void=()=>{};
  rec.lang=lang;rec.continuous=true;rec.interimResults=false;rec.maxAlternatives=1;
  const stop=()=>{stopped=true;activeUtterance=false;rec.onend=null;rec.onresult=null;rec.onerror=null;rec.onspeechstart=null;try{rec.abort()}catch{/* already idle */}};
  rec.onspeechstart=()=>{if(!stopped&&!e.muted()&&!activeUtterance){activeUtterance=true;e.onset();}};
  rec.onresult=event=>{if(e.muted()||stopped)return;for(let i=event.resultIndex;i<event.results.length;i++){const r=event.results[i];if(r.isFinal){activeUtterance=false;e.text(r[0].transcript,r[0].confidence>0&&r[0].confidence<0.56);}}};
  rec.onerror=event=>{activeUtterance=false;if(event.error==="no-speech")return;const msg="Browser microphone stopped ("+event.error+"). Staff can reconnect or choose local speech.";stop();if(started)e.lost(msg);else failStart(Error(msg));};
  rec.onend=()=>{activeUtterance=false;if(!stopped){try{rec.start();}catch{stop();e.lost("Listening stopped. Ask staff to reconnect.");}}};
  await new Promise<void>((resolve,reject)=>{const timer=setTimeout(()=>{stop();reject(Error("Browser recognition did not start."));},8000);failStart=err=>{clearTimeout(timer);reject(err)};rec.onstart=()=>{started=true;clearTimeout(timer);resolve();};try{rec.start();}catch(error){clearTimeout(timer);stop();reject(error);}});
  return stop;
}
function sleep(ms:number,signal:AbortSignal){
  return new Promise<void>((resolve,reject)=>{
    if(signal.aborted){reject(signal.reason??new Error("Aborted"));return;}
    const t=setTimeout(()=>{signal.removeEventListener("abort",onAbort);resolve();},ms);
    const onAbort=()=>{clearTimeout(t);reject(signal.reason??new Error("Aborted"));};
    signal.addEventListener("abort",onAbort,{once:true});
  });
}
function createResampler(inRate:number,outRate=16000){
  if(!inRate||inRate===outRate)return (block:Float32Array)=>block;
  const step=inRate/outRate;
  let pos=0,prev=0,hasPrev=false;
  return (block:Float32Array):Float32Array=>{
    if(!block.length)return block;
    const est=Math.max(0,Math.ceil((block.length-pos)/step));
    const out=new Float32Array(est);
    let k=0;
    while(pos<block.length){
      const idx=Math.floor(pos),frac=pos-idx;
      const a=idx<0?(hasPrev?prev:block[0]):block[idx];
      const b=idx+1<block.length?block[idx+1]:block[block.length-1];
      out[k++]=a+(b-a)*frac;
      pos+=step;
    }
    prev=block[block.length-1];hasPrev=true;pos-=block.length;
    return k===out.length?out:out.subarray(0,k);
  };
}
export async function armLocal(e:Events):Promise<()=>void>{
  if(!navigator.mediaDevices?.getUserMedia)throw Error("Use localhost or HTTPS to enable the microphone.");
  let health:Response;
  try{health=await fetch("/api/health",{signal:AbortSignal.timeout(4500)});}catch{throw Error("Local speech service unavailable.");}
  if(!health.ok||!(await health.json()).offlineVoice)throw Error("Local speech service unavailable.");
  const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,channelCount:1}});
  let context:AudioContext|undefined;let stopped=false,busy=false;const abort=new AbortController();
  const stop=()=>{stopped=true;abort.abort();stream.getTracks().forEach(t=>{t.onended=null;t.stop();});if(context&&context.state!=="closed")void context.close().catch(()=>{});};
  try{
    context=new AudioContext({sampleRate:16000});await context.resume();
    const resample=createResampler(context.sampleRate||16000,16000);
    await context.audioWorklet.addModule("/pcm-worklet.js");
    const src=context.createMediaStreamSource(stream), node=new AudioWorkletNode(context,"capture-pcm"), silent=context.createGain();
    silent.gain.value=0;src.connect(node);node.connect(silent);silent.connect(context.destination);
    let packets:Float32Array[]=[],lead:Float32Array[]=[],quiet=0,total=0,voiced=false;
    function clear(){packets=[];lead=[];quiet=0;total=0;voiced=false;}
    async function finish(){
      const samples=new Int16Array(total);let at=0;
      for(const block of packets){for(const v of block)samples[at++]=Math.round(Math.max(-1,Math.min(1,v))*32767);}
      clear();busy=true;
      const delays=[250,650];
      try{
        for(let attempt=0;attempt<3;attempt++){
          let res:Response;
          try{
            res=await fetch("/api/recognize",{method:"POST",headers:{"Content-Type":"application/octet-stream"},body:samples.buffer,signal:AbortSignal.any([abort.signal,AbortSignal.timeout(6500)])});
          }catch(err){
            if(stopped||abort.signal.aborted)return;
            if((err as Error)?.name==="TimeoutError"){
              if(attempt<2){await sleep(delays[attempt],abort.signal);continue;}
              e.warn?.("Voice service timed out. Please repeat.");return;
            }
            throw err;
          }
          if(res.ok){
            const d=await res.json();
            if(!stopped&&d.text)e.text(d.text,Boolean(d.uncertain)||d.text.includes("[unk]"));
            return;
          }
          if(res.status===503||res.status===429||res.status===408){
            if(attempt<2){
              const ra=Number(res.headers?.get?.("Retry-After"));
              const waitMs=Number.isFinite(ra)&&ra>0?Math.min(2500,Math.round(ra*1000)):delays[attempt];
              await sleep(waitMs,abort.signal);continue;
            }
            e.warn?.("Voice service busy. Please repeat.");return;
          }
          if(res.status===400||res.status===415){e.warn?.("Could not process audio clip. Please repeat.");return;}
          throw Error("Speech service unavailable.");
        }
      }catch{if(!stopped&&!abort.signal.aborted){stop();e.lost("Listening stopped. Staff can reconnect the microphone.");}}finally{busy=false;}
    }
    node.port.onmessage=({data}:{data:Float32Array})=>{
      if(stopped||busy||e.muted()){clear();return;}
      const b=resample(data);if(!b.length)return;
      const loud=Math.sqrt(b.reduce((s,x)=>s+x*x,0)/b.length)>0.014;
      if(!voiced){if(!loud){lead=[...lead.slice(-2),b];return;}e.onset();voiced=true;packets=[...lead];total=lead.reduce((s,v)=>s+v.length,0);}
      packets.push(b);total+=b.length;quiet=loud?0:quiet+b.length;
      if(quiet>=9500||total>=175000)void finish();
    };
    const track=stream.getAudioTracks()[0];
    if(track)track.onended=()=>{if(!stopped){stop();e.lost("Microphone disconnected. Draft preserved. Ask staff to reconnect.");}};
    return stop;
  }catch(err){stop();throw err;}
}
