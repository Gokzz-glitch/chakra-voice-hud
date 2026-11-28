class CapturePCM extends AudioWorkletProcessor {
  constructor(){super();this.samples=[];}
  process(inputs){
    const channel=inputs[0]?.[0];
    if(channel){for(const v of channel)this.samples.push(v);
      if(this.samples.length>=1024){this.port.postMessage(Float32Array.from(this.samples));this.samples=[];}}
    return true;
  }
}
registerProcessor("capture-pcm",CapturePCM);
