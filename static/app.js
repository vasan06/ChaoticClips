/* ChaoticClips Studio: embedded reference preview + authorized local export. */
"use strict";
const $ = id => document.getElementById(id);
let ytPlayer=null, ytReady=false, sourceId=null, sourceDuration=0, duration=0, clips=[], selected=null, busy=false, sourceObjectUrl=null;
let previewEnd=null, lastPlayerMode="empty", videoReferenceId=null, localFileName="";
const local=$("localVideo"), vertical=$("verticalVideo");
const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
const seconds=(v, fallback=0)=>{ const n=Number(v);return Number.isFinite(n)?n:fallback; };
const parseTime=v=>{const p=String(v).trim().split(":");if(p.length>3||p.some(x=>!/^\d+(\.\d+)?$/.test(x)))return NaN;const n=p.map(Number);if(p.length>1&&n.slice(1).some(x=>x>=60))return NaN;return n.reduce((a,b)=>a*60+b,0)};
const inputTime=s=>{s=Math.max(0,s);const h=Math.floor(s/3600),m=Math.floor(s%3600/60),sec=(s%60).toFixed(s%1?2:0).padStart(2,"0");return h?String(h).padStart(2,"0")+":"+String(m).padStart(2,"0")+":"+sec:String(m).padStart(2,"0")+":"+sec};
const stamp=s=>{s=Math.floor(Math.max(0,s));return [Math.floor(s/3600),Math.floor(s%3600/60),s%60].map(n=>String(n).padStart(2,"0")).join(":");};
const status=(text,error=false)=>{$("message").textContent=text;$("message").style.color=error?"#ff9f9f":"#9cbbff"};
const current=()=> lastPlayerMode==="local"?local.currentTime:(ytPlayer && ytPlayer.getCurrentTime?ytPlayer.getCurrentTime():0);
const effectiveDuration=()=>lastPlayerMode==="local"?sourceDuration:duration;
const maxLength=()=>clamp(seconds($("maxDuration").value,45),1,180);
const getBounds=()=>({start:parseTime($("start").value),end:parseTime($("end").value)});
function renderSelection(){const el=$("selectionBar"),d=effectiveDuration(),{start,end}=getBounds();if(!d||!Number.isFinite(start)||!Number.isFinite(end)||start<0||end<=start){el.hidden=true;return;}el.hidden=false;el.style.left=(Math.min(start/d,1)*100)+"%";el.style.width=(Math.max(0,Math.min(end,d)-start)/d*100)+"%";$("selectionTimes").textContent=inputTime(start)+" – "+inputTime(end);}
function setSourceInfo(){const has=Boolean(sourceId);$("sourceInfo").textContent=has?localFileName+" · "+stamp(sourceDuration)+" · ready for export":"No export source selected (YouTube reference remains playable)";}
function updatePlayerHint(){
 const ref=lastPlayerMode==="youtube";
 $("playerMode").textContent=ref?"YouTube reference":lastPlayerMode==="local"?"Export media":"Ready";
 $("playerHint").textContent=ref?"This is a YouTube streaming reference. Use the timeline to select and preview sections; MP4 export requires authorized video media.":lastPlayerMode==="local"?"The local video is an editable media source. Preview framing on the right and export clips below.":"Paste a YouTube URL to preview segments or add an authorized source file to export MP4.";
 $("switchYoutube").disabled=!videoReferenceId;
 $("switchLocal").disabled=!sourceId;
 $("switchYoutube").classList.toggle("active-source",ref);
 $("switchLocal").classList.toggle("active-source",lastPlayerMode==="local");
}
function updateRange(){
 const limit=effectiveDuration(), max=maxLength();$("maxDuration").value=String(max);
 let start=clamp(parseTime($("start").value),0,Math.max(0,limit||1e9));
 if(!Number.isFinite(start))return status("Start must be MM:SS or HH:MM:SS",true);
 if(limit>0&&start>=limit)start=Math.max(0,limit-.1);
 $("start").value=inputTime(start);
 const end=limit>0?Math.min(start+max,limit):start+max;
 $("end").value=inputTime(end);
 $("calculated").textContent="Start "+stamp(start)+" → End "+stamp(end)+" · "+(end-start).toFixed(1)+"s (maximum "+max+"s)";renderSelection();
}
function adjustEnd(){
 const start=parseTime($("start").value),limit=effectiveDuration()||1e9;
 if(!Number.isFinite(start))return status("Invalid start timestamp",true);
 const end=clamp(parseTime($("end").value),start,Math.min(start+maxLength(),limit));
 if(!Number.isFinite(end))return status("Invalid end timestamp",true);
 $("end").value=inputTime(end);
 $("calculated").textContent="Selected duration: "+(end-start).toFixed(1)+"s (maximum "+maxLength()+"s)";renderSelection();
}
function videoId(url){
 try{const u=new URL(url), h=u.hostname.toLowerCase().replace(/^www\./,"");
 let id=null;
 if(h==="youtu.be")id=u.pathname.slice(1).split("/")[0];
 if(["youtube.com","m.youtube.com","music.youtube.com"].includes(h)) {
   id=u.pathname.startsWith("/shorts/")||u.pathname.startsWith("/embed/")?u.pathname.split("/")[2]:u.searchParams.get("v");
 }
 return id&&/^[a-zA-Z0-9_-]{11}$/.test(id)?id:null;
 }catch{return null}
}
window.onYouTubeIframeAPIReady=()=>{ytReady=true;};
function makeYoutubeContainer(){
 if(ytPlayer){try{ytPlayer.destroy();}catch{}ytPlayer=null;}
 const old=$("youtube");
 if(old)old.remove();
 const div=document.createElement("div");
 div.id="youtube";
 div.style.display="block";
 $("videoShell").prepend(div);
}
$("loadYt").onclick=()=>{
 const id=videoId($("ytUrl").value.trim());
 if(!id)return status("Enter a valid YouTube video URL",true);
 if(!window.YT?.Player)return status("YouTube player is still loading. Check connectivity or retry shortly.",true);
 videoReferenceId=id;
 makeYoutubeContainer();
 duration=0;
 showPlayer("youtube");
 ytPlayer=new YT.Player("youtube",{videoId:id,playerVars:{playsinline:1,rel:0,enablejsapi:1,origin:location.origin},
 events:{onReady:e=>{
 e.target.getIframe().style.display=lastPlayerMode==="youtube"?"block":"none";
 duration=e.target.getDuration()||0;
 const iframe=e.target.getIframe?.();if(iframe)iframe.style.display="block";
 $("seek").max=duration||1;
 updateRange();renderTimeline();
 status("YouTube reference is ready. You can preview intervals without downloading the full video.");
 },onStateChange:e=>{
 if(e.data===1){const d=e.target.getDuration()||duration;if(d!==duration){duration=d;renderTimeline();} }
 },onError:e=>status("YouTube video cannot play here (player error "+e.data+"). It may block embedding or be unavailable.",true)
 }});
};
$("switchYoutube").onclick=()=>{
 if(!videoReferenceId)return;
 showPlayer("youtube");renderTimeline();renderSelection();
};
$("switchLocal").onclick=()=>{
 if(!sourceId)return;
 showPlayer("local");renderTimeline();renderSelection();
};
function seekTo(s){
 const t=clamp(s,0,effectiveDuration()||1e9);
 if(lastPlayerMode==="local"){local.currentTime=t;vertical.currentTime=t;}
 else if(ytPlayer&&ytPlayer.seekTo)ytPlayer.seekTo(t,true);
}
$("markStart").onclick=()=>{$("start").value=inputTime(current());updateRange()};
$("markEnd").onclick=()=>{$("end").value=inputTime(current());adjustEnd()};
$("start").onchange=updateRange;$("start").onblur=updateRange;
$("maxDuration").oninput=updateRange;
$("end").onchange=adjustEnd;$("end").onblur=adjustEnd;
$("seek").oninput=()=>seekTo(seconds($("seek").value));
function updateRuler(){
 const d=effectiveDuration(),r=$("timelineRuler");
 r.replaceChildren();
 if(!d)return;
 const slots= d<=900?5:d<=3600?7:9;
 for(let i=0;i<slots;i++){
  const pos=i/(slots-1),n=document.createElement("span");
  n.textContent=stamp(d*pos);n.style.left=(pos*100)+"%";
  n.style.transform=i===0?"translateX(0)":i===slots-1?"translateX(-100%)":"translateX(-50%)";
  r.append(n);
 }
}
$("jumpButton").onclick=()=>{
 const t=parseTime($("jumpTime").value);
 if(!Number.isFinite(t)||t<0||t>effectiveDuration())return status("Enter a timestamp within the video, e.g. 15:30",true);
 seekTo(t);status("Jumped to "+inputTime(t));
};
$("jumpTime").addEventListener("keydown",e=>{if(e.key==="Enter")$("jumpButton").click()});
function stopClipPreview(){
 previewEnd=null;
 if(lastPlayerMode==="local")local.pause();
 else if(ytPlayer&&ytPlayer.pauseVideo)ytPlayer.pauseVideo();
}
$("stopPreview").onclick=()=>{stopClipPreview();status("Clip preview stopped")};
$("previewClip").onclick=()=>{
 const {start,end}=getBounds(),d=effectiveDuration();
 if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||end<=start||end>d)return status("Mark a valid clip within the video first",true);
 previewEnd=end;seekTo(start);
 if(lastPlayerMode==="local"){local.play().catch(()=>status("Press play in the video to preview",true))}
 else if(ytPlayer&&ytPlayer.playVideo)ytPlayer.playVideo();
 else status("Load a video first",true);
};
function renderTimeline(){
 updateRuler();
 paint();
 renderSelection();
}

function clipFromForm(){
 const {start,end}=getBounds(),limit=effectiveDuration();
 if(!limit)return status("Load a video first",true),null;
 if(!Number.isFinite(start)||!Number.isFinite(end))return status("Enter valid timestamps: MM:SS or HH:MM:SS",true),null;
 if(start<0||start>=limit||end>limit+.05)return status("Clip must be inside video duration",true),null;
 if(end<=start)return status("End must follow start",true),null;
 if(end-start>maxLength()+.001)return status("Clip exceeds maximum duration",true),null;
 return {id:crypto.randomUUID(),start,end,title:$("clipTitle").value.trim()||"Highlight",caption:$("caption").value,quality:+$("quality").value,crop:$("crop").value,burnCaption:$("burnCaption").checked,maxSeconds:maxLength()};
}
$("addClip").onclick=()=>{const clip=clipFromForm();if(!clip)return;clips.push(clip);selected=clip.id;paint();status("Clip added")};
function paint(){
 $("clipCount").textContent=String(clips.length);
 $("clipList").replaceChildren();$("markers").replaceChildren();
 if(!clips.length){const p=document.createElement("p");p.className="muted";p.textContent="No clips yet. Mark a start, then add one.";$("clipList").append(p)}
 for(const clip of clips){
 const row=document.createElement("div");row.className="clip-row"+(clip.id===selected?" selected":"");
 const info=document.createElement("div"),title=document.createElement("strong"),meta=document.createElement("p");
 title.textContent=clip.title;meta.textContent=stamp(clip.start)+" – "+stamp(clip.end)+" · "+(clip.end-clip.start).toFixed(1)+"s";
 info.append(title,meta);const actions=document.createElement("div");actions.className="actions";
 const pick=document.createElement("button");pick.className="subtle";pick.textContent="Edit";pick.onclick=()=>selectClip(clip.id);
 const del=document.createElement("button");del.className="subtle";del.textContent="Remove";del.onclick=()=>{clips=clips.filter(c=>c.id!==clip.id);if(selected===clip.id)selected=null;paint()};
 actions.append(pick,del);row.append(info,actions);$("clipList").append(row);
 const limit=effectiveDuration();if(limit){const marker=document.createElement("span");marker.style.left=(clip.start/limit*100)+"%";marker.style.width=((clip.end-clip.start)/limit*100)+"%";$("markers").append(marker)}
 }
}
function selectClip(id){
 const clip=clips.find(c=>c.id===id);if(!clip)return;
 selected=id;$("start").value=inputTime(clip.start);$("maxDuration").value=clip.maxSeconds;$("end").value=inputTime(clip.end);
 $("clipTitle").value=clip.title;$("caption").value=clip.caption;$("quality").value=String(clip.quality);
 $("crop").value=clip.crop;$("burnCaption").checked=clip.burnCaption;
 adjustEnd();seekTo(clip.start);paint();updatePreview();
}
async function updateExportReady(){
 const el=$("exportReady");
 if(!sourceId){el.textContent="YouTube reference ready for timestamp preview. MP4 export needs a matching authorized source video.";return}
 el.textContent="Checking FFmpeg…";
 try{const r=await fetch("/api/health"),j=await r.json();
 el.textContent=!j.ffmpeg||!j.ffprobe?"Export unavailable: install FFmpeg and ffprobe on the server PATH.":"Ready to export from uploaded local video.";
 }catch{el.textContent="Could not check export service. Is the backend running?"}
}
function updatePreview(){
 $("captionPreview").textContent=$("caption").value;
 $("verticalVideo").parentElement.classList.toggle("fit",$("crop").value==="pad");
}
$("caption").oninput=updatePreview;$("crop").onchange=updatePreview;
$("importAi").onclick=()=>{
 let data;try{data=JSON.parse($("aiJson").value)}catch{return status("Invalid JSON. Use double quotes around keys/text, e.g. [{\"start\":\"04:30\",\"end\":\"05:00\"}]",true)}
 if(!Array.isArray(data))return status("Expected an array of clips",true);
 const limit=effectiveDuration();if(!limit)return status("Load a video before importing suggestions",true);
 let added=0;
 for(const item of data.slice(0,100)){
 if(!item||typeof item!=="object")continue;
 const start=parseTime(item.start),rawEnd=item.end==null?NaN:parseTime(item.end);
 if(!Number.isFinite(start)||start<0||start>=limit)continue;
 const end=clamp(Number.isFinite(rawEnd)?rawEnd:start+maxLength(),start,Math.min(limit,start+maxLength()));
 if(end<=start)continue;
 clips.push({id:crypto.randomUUID(),start,end,title:String(item.title||"AI highlight").slice(0,100),caption:String(item.caption||"").slice(0,250),quality:1080,crop:"crop",burnCaption:false,maxSeconds:maxLength()});added++;
 }
 paint();status("Imported "+added+" clip(s). Review timestamps before exporting.");
};
async function clearSource(){
 if(sourceId){try{await fetch("/api/source/"+sourceId,{method:"DELETE"})}catch{}sourceId=null}
 if(sourceObjectUrl){URL.revokeObjectURL(sourceObjectUrl);sourceObjectUrl=null}
 sourceDuration=0;localFileName="";local.removeAttribute("src");vertical.removeAttribute("src");local.load();vertical.load();
 setSourceInfo();
 if(lastPlayerMode==="local")showPlayer(videoReferenceId?"youtube":"empty");
 updatePlayerHint();
 updateExportReady();renderTimeline();
}
$("clearSource").onclick=()=>{clearSource();status("Local source cleared")};
$("localFile").onchange=async e=>{
 const file=e.target.files[0];if(!file)return;
 if(file.size>2*1024**3)return status("File exceeds 2 GiB",true);
 await clearSource();status("Uploading owned video…");
 const fd=new FormData();fd.append("file",file);
 try{const response=await fetch("/api/source",{method:"POST",body:fd});const data=await response.json();
 if(!response.ok)throw Error(data.detail||"Upload failed");
 sourceId=data.source_id;sourceDuration=data.duration;localFileName=file.name;
 sourceObjectUrl=URL.createObjectURL(file);
 updateExportReady();
 local.src=sourceObjectUrl;vertical.src=sourceObjectUrl;
 // Keep the YouTube reference visible if it was already open.
 if(!videoReferenceId)showPlayer("local");
 else {showPlayer("youtube");status("Source is ready. Switch to media source to inspect 9:16 framing.");}
 setSourceInfo();updatePlayerHint();
 $("seek").max=String(sourceDuration);updateRange();renderTimeline();updatePreview();status("Owned video ready for preview and export");
 }catch(err){status(err.message,true)}
};
local.ontimeupdate=()=>{
 if(lastPlayerMode==="local"){
  if(Math.abs(vertical.currentTime-local.currentTime)>.35)vertical.currentTime=local.currentTime;
  syncTime();
 }
};
function syncTime(){
 if(previewEnd!==null && current()>=previewEnd-0.1){stopClipPreview();status("Clip preview finished")};
 const t=current(),max=effectiveDuration();$("timeLabel").textContent=stamp(t)+" / "+stamp(max);
 if(lastPlayerMode==="youtube"&&max>0&&$("timelineRuler").children.length===0)updateRuler();
 if(document.activeElement!==$("seek")){$("seek").max=String(max||1);$("seek").value=String(t)}
}
setInterval(syncTime,300);
async function exportOne(clip){
 if(!sourceId)return status("Export needs an authorized source video file. The YouTube embedded player supplies playback, not media bytes. Add the matching file with the import button above.",true);
 if(clip.end>sourceDuration+.05)return status("Export end "+inputTime(clip.end)+" exceeds the imported file length "+inputTime(sourceDuration),true);
 if(busy)return;
 busy=true;$("exportClip").disabled=true;$("exportAll").disabled=true;
 status("Encoding "+clip.title+"…");
 try{
 const response=await fetch("/api/export",{method:"POST",headers:{"Content-Type":"application/json"},
 body:JSON.stringify({source_id:sourceId,start:clip.start,end:clip.end,max_seconds:clip.maxSeconds,quality:clip.quality,crop:clip.crop,caption:clip.caption,burn_caption:clip.burnCaption,name:clip.title})});
 if(!response.ok){let data={};try{data=await response.json()}catch{}throw Error(typeof data.detail==="string"?data.detail:("Export HTTP "+response.status+"; check FFmpeg and uploaded source"))}
 const blob=await response.blob(),url=URL.createObjectURL(blob),a=document.createElement("a");
 a.href=url;a.download=(clip.title.replace(/[^a-zA-Z0-9_-]/g,"-")||"clip")+".mp4";document.body.append(a);a.click();a.remove();
 setTimeout(()=>URL.revokeObjectURL(url),30000);status("Export complete: "+a.download);
 }catch(err){status(err.message,true)}finally{busy=false;$("exportClip").disabled=false;$("exportAll").disabled=false}
}
$("exportClip").onclick=async()=>{const clip=clipFromForm();if(clip)await exportOne(clip)};
$("exportAll").onclick=async()=>{
 if(!sourceId)return status("Add an authorized source video to export clips.",true);
 if(!clips.length)return status("Add clips first",true);
 if(clips.length>20)return status("Export up to 20 clips in one batch.",true);
 if(clips.some(clip=>clip.end>sourceDuration+.05))return status("At least one clip is beyond the local source duration.",true);
 if(busy)return;
 busy=true;$("exportAll").disabled=true;$("exportClip").disabled=true;
 status("Encoding "+clips.length+" clips and preparing one ZIP download…");
 try{
  const payload={source_id:sourceId,clips:clips.map(clip=>({
   source_id:sourceId,start:clip.start,end:clip.end,max_seconds:clip.maxSeconds,
   quality:clip.quality,crop:clip.crop,caption:clip.caption,burn_caption:clip.burnCaption,name:clip.title
  }))};
  const response=await fetch("/api/export/batch",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
  if(!response.ok){let data={};try{data=await response.json()}catch{}throw Error(typeof data.detail==="string"?data.detail:"Batch export HTTP "+response.status)}
  const blob=await response.blob(),url=URL.createObjectURL(blob),a=document.createElement("a");
  a.href=url;a.download="chaoticclips-batch.zip";document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),60000);
  status("Batch export ready: chaoticclips-batch.zip ("+clips.length+" clips)");
 }catch(err){status(err.message,true)}
 finally{busy=false;$("exportAll").disabled=false;$("exportClip").disabled=false}
};
window.addEventListener("beforeunload",()=>{if(sourceObjectUrl)URL.revokeObjectURL(sourceObjectUrl)});
updateRange();updatePreview();updateExportReady();updatePlayerHint();
