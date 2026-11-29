type Events={onset:()=>void; text:(raw:string,uncertain:boolean)=>void; lost:(message:string)=>void; muted:()=>boolean};
type RecognitionResult = {isFinal:boolean;length:number;[i:number]:{transcript:string;confidence:number}};
type Recognizer = {lang:string;continuous:boolean;interimResults:boolean;maxAlternatives:number; onresult:((e:{resultIndex:number;results:ArrayLike<RecognitionResult>})=>void)|null; onspeechstart:(()=>void)|null;onerror:((e:{error:string})=>void)|null;onend:(()=>void)|null;onstart:(()=>void)|null;start():void;abort():void};
type RecognitionCtor=new()=>Recognizer;
export function browserRecognition(){const b=window as Window & {SpeechRecognition?:RecognitionCtor;webkitSpeechRecognition?:RecognitionCtor};return b.SpeechRecognition||b.webkitSpeechRecognition;}
export async function armBrowser(lang:string,e:Events):Promise<()=>void>{
  const Ctor=browserRecognition();if(!Ctor)throw Error("Browser speech recognition is unavailable.");
  const rec=new Ctor();let stopped=false,started=false,failStart:(error:Error)=>void=()=>{};
  rec.lang=lang;rec.continuous=true;rec.interimResults=false;rec.maxAlternatives=1;
  const stop=()=>{stopped=true;rec.onend=null;rec.onresult=null;rec.onerror=null;try{rec.abort()}catch{/* already idle */}};
  rec.onspeechstart=()=>{if(!e.muted())e.onset();};
  rec.onresult=event=>{if(e.muted()||stopped)return;for(let i=event.resultIndex;i<event.results.length;i++){const r=event.results[i];if(r.isFinal)e.text(r[0].transcript,r[0].confidence>0&&r[0].confidence<0.56);}};
  rec.onerror=event=>{if(event.error==="no-speech")return;const msg="Browser microphone stopped ("+event.error+"). Staff can reconnect or choose local speech.";stop();if(started)e.lost(msg);else failStart(Error(msg));};
  rec.onend=()=>{if(!stopped){try{rec.start();}catch{stop();e.lost("Listening stopped. Ask staff to reconnect.");}}};
  await new Promise<void>((resolve,reject)=>{const timer=setTimeout(()=>{stop();reject(Error("Browser recognition did not start."));},8000);failStart=err=>{clearTimeout(timer);reject(err)};rec.onstart=()=>{started=true;clearTimeout(timer);resolve();};try{rec.start();}catch(error){clearTimeout(timer);stop();reject(error);}});
  return stop;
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
    await context.audioWorklet.addModule("/pcm-worklet.js");
    const src=context.createMediaStreamSource(stream), node=new AudioWorkletNode(context,"capture-pcm"), silent=context.createGain();
    silent.gain.value=0;src.connect(node);node.connect(silent);silent.connect(context.destination);
    let packets:Float32Array[]=[],lead:Float32Array[]=[],quiet=0,total=0,voiced=false;
    function clear(){packets=[];lead=[];quiet=0;total=0;voiced=false;}
    async function finish(){
      const samples=new Int16Array(total);let at=0;
      for(const block of packets){for(const v of block)samples[at++]=Math.round(Math.max(-1,Math.min(1,v))*32767);}
      clear();busy=true;
      try{const res=await fetch("/api/recognize",{method:"POST",headers:{"Content-Type":"application/octet-stream"},body:samples.buffer,signal:AbortSignal.any([abort.signal,AbortSignal.timeout(6500)])});
        if(!res.ok)throw Error("Speech service unavailable.");const d=await res.json();if(!stopped&&d.text)e.text(d.text,Boolean(d.uncertain)||d.text.includes("[unk]"));
      }catch{if(!stopped){stop();e.lost("Listening stopped. Staff can reconnect the microphone.");}}finally{busy=false;}
    }
    node.port.onmessage=({data:b}:{data:Float32Array})=>{
      if(stopped||busy||e.muted()){clear();return;}
      const loud=Math.sqrt(b.reduce((s,x)=>s+x*x,0)/b.length)>0.014;
      if(!voiced){if(!loud){lead=[...lead.slice(-2),b];return;}e.onset();voiced=true;packets=lead;total=lead.reduce((s,v)=>s+v.length,0);}
      packets.push(b);total+=b.length;quiet=loud?0:quiet+b.length;
      if(quiet>=9500||total>=175000)void finish();
    };
    stream.getAudioTracks()[0].onended=()=>{if(!stopped){stop();e.lost("Microphone disconnected. Draft preserved. Ask staff to reconnect.");}};
    return stop;
  }catch(err){stop();throw err;}
}
