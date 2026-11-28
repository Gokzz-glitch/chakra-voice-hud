import test from 'node:test';
import assert from 'node:assert/strict';
import {initial, command, demoScript, report} from '../src/session.ts';
const original={time:6.25,image:'frame-75'}, later={time:18,image:'frame-216'};
const say=(state,text,frame=later,uncertain=false)=>command(state,'Chakra, '+text,frame,uncertain);
const start=(index=0)=>say(initial(index),'start procedure');
test('requires an addressed wake word and ignores ordinary speech',()=>{
 const s=start();for(const words of ['mark this frame','please say Chakra confirm close','confirm finding'])assert.equal(command(s,words,original),s);
});
test('draft and correction preserve original words, frame and confirmation count',()=>{
 let s=say(start(),'mark this frame ascending colon aaru millimetres',original);
 assert.equal(s.pending.size,6);assert.equal(s.findings.length,0);s=say(s,'correct size to sixteen');
 assert.equal(s.pending.size,16);s=say(s,'confirm finding');s=say(s,'confirm finding');
 assert.equal(s.findings.length,1);const f=s.findings[0];assert.equal(f.time,6.25);assert.equal(f.image,original.image);assert.match(f.original,/aaru/);assert.equal(f.corrections.length,1);
});
test('ambiguous measurements await clarification; uncertainty cannot confirm',()=>{
 let s=say(start(),'mark this frame ascending colon six or sixteen',original);assert.equal(s.pending.size,null);
 s=say(s,'confirm finding');assert.equal(s.findings.length,0);s=say(s,'size chhe');assert.equal(s.pending.size,6);
 s=say(s,'confirm finding',later,true);assert.equal(s.findings.length,0);s=say(s,'confirm finding');assert.equal(s.findings.length,1);
});
test('interrupted capture requests missing fields and can be cancelled',()=>{
 let s=say(start(),'mark this frame',original);assert.match(s.reply,/region/);s=say(s,'site rectum');assert.match(s.reply,/size/);
 s=say(s,'end procedure');assert.equal(s.phase,'Procedure');s=say(s,'cancel');assert.equal(s.pending,null);assert.equal(s.findings.length,0);
});
test('pathology is case scoped; empty case supplies no prior finding',()=>{
 const a=say(start(),'pichla report dikhao'), b=say(start(1),'check prior pathology');assert.match(a.reply,/2025.*tubular adenoma/);assert.match(b.reply,/No prior pathology/);
});
test('review, resume and explicit close protect pending notes',()=>{
 let s=say(start(),'note biopsy taken');assert.equal(s.notes.length,0);s=say(s,'end procedure');assert.equal(s.phase,'Procedure');
 s=say(s,'confirm note');assert.equal(report(s),'biopsy taken');s=say(s,'end procedure');assert.match(s.reply,/Close this demo case/);s=say(s,'cancel');assert.equal(s.phase,'Procedure');
 s=say(s,'end procedure');s=say(s,'confirm close');assert.equal(s.phase,'Closed');assert.equal(say(s,'start procedure'),s);
});
test('a missing video frame cannot create a draft',()=>{assert.equal(say(start(),'mark this frame',{time:0,image:''}).pending,null)});
test('guided replay completes one corrected finding, one note and one case',()=>{
 const s=demoScript.reduce((s,t)=>command(s,t,original),initial());assert.equal(s.phase,'Closed');assert.equal(s.findings.length,1);assert.equal(s.findings[0].size,16);assert.equal(s.notes.length,1);
});
