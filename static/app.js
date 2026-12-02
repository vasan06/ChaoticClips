/* ChaoticClips Studio: embedded reference preview + authorized local export. */
"use strict";
const $ = id => document.getElementById(id);
let ytPlayer=null, ytReady=false, sourceId=null, sourceDuration=0, duration=0, clips=[], selected=null, busy=false, sourceObjectUrl=null;
let previewEnd=null, lastPlayerMode="empty";
const local=$("localVideo"), vertical=$("verticalVideo");
const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
const seconds=(v, fallback=0)=>{ const n=Number(v);return Number.isFinite(n)?n:fallback; };
const parseTime=v=>{const p=String(v).trim().split(":");if(p.length>3||p.some(x=>!/^\d+(\.\d+)?$/.test(x)))return NaN;const n=p.map(Number);if(p.length>1&&n.slice(1).some(x=>x>=60))return NaN;return n.reduce((a,b)=>a*60+b,0)};
const inputTime=s=>{s=Math.max(0,s);const h=Math.floor(s/3600),m=Math.floor(s%3600/60),sec=(s%60).toFixed(s%1?2:0).padStart(2,"0");return h?String(h).padStart(2,"0")+":"+String(m).padStart(2,"0")+":"+sec:String(m).padStart(2,"0")+":"+sec};
const stamp=s=>{s=Math.floor(Math.max(0,s));return [Math.floor(s/3600),Math.floor(s%3600/60),s%60].map(n=>String(n).padStart(2,"0")).join(":");};
const status=(text,error=false)=>{$("message").textContent=text;$("message").style.color=error?"#ff9f9f":"#9cbbff"};
const current=()=> local.style.display==="block"?local.currentTime:(ytReady && ytPlayer && ytPlayer.getCurrentTime?ytPlayer.getCurrentTime():0);
const effectiveDuration=()=>local.style.display==="block"?sourceDuration:duration;
const maxLength=()=>clamp(seconds($("maxDuration").value,45),1,180);
const getBounds=()=>{const limit=effectiveDuration();const start=clamp(parseTime($("start").value),0,limit>0?limit:1e9);const end=clamp(parseTime($("end").value),start,limit>0?limit:1e9);return {start,end};};
function updateRange(){
 const limit=effectiveDuration(), max=maxLength();$("maxDuration").value=String(max);
 let start=clamp(parseTime($("start").value),0,Math.max(0,limit||1e9));
 if(!Number.isFinite(start))return status("Start must be MM:SS or HH:MM:SS",true);
 if(limit>0&&start>=limit)start=Math.max(0,limit-.1);
 $("start").value=inputTime(start);
 const end=limit>0?Math.min(start+max,limit):start+max;
 $("end").value=inputTime(end);
 $("calculated").textContent="Start "+stamp(start)+" → End "+stamp(end)+" · "+(end-start).toFixed(1)+"s (maximum "+max+"s)";
}
function adjustEnd(){
 const start=parseTime($("start").value),limit=effectiveDuration()||1e9;
 if(!Number.isFinite(start))return status("Invalid start timestamp",true);
 const end=clamp(parseTime($("end").value),start,Math.min(start+maxLength(),limit));
 if(!Number.isFinite(end))return status("Invalid end timestamp",true);
 $("end").value=inputTime(end);
 $("calculated").textContent="Selected duration: "+(end-start).toFixed(1)+"s (maximum "+maxLength()+"s)";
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
window.onYouTubeIframeAPIReady=()=>{ytReady=true};
function showPlayer(mode){
 lastPlayerMode=mode;
 $("youtube").style.display=mode==="youtube"?"block":"none";
 local.style.display=mode==="local"?"block":"none";
 $("emptyVideo").style.display=mode==="empty"?"grid":"none";
 if(mode==="local"){vertical.style.display="block";$("previewPlaceholder").style.display="none";}
 else {vertical.style.display="none";$("previewPlaceholder").style.display="grid";}
}
$("loadYt").onclick=()=>{
 const id=videoId($("ytUrl").value.trim());
 if(!id)return status("Enter a valid YouTube video URL",true);
 if(!ytReady||!window.YT||!YT.Player)return status("YouTube API is loading; try again",true);
 showPlayer("youtube");local.pause();duration=0;
 if(ytPlayer&&ytPlayer.destroy)ytPlayer.destroy();
 $("youtube").innerHTML="";
 ytPlayer=new YT.Player("youtube",{videoId:id,playerVars:{playsinline:1,rel:0},events:{onReady:e=>{
 duration=e.target.getDuration()||0;$("seek").max=duration||1;updateRange();renderTimeline();status("YouTube preview ready. Export requires a separately imported owned video.");
 },onStateChange:e=>{if(e.data===1){duration=e.target.getDuration()||duration;}}}});
};
function seekTo(s){
 const t=clamp(s,0,effectiveDuration()||1e9);
 if(local.style.display==="block"){local.currentTime=t;vertical.currentTime=t;}
 else if(ytPlayer&&ytPlayer.seekTo)ytPlayer.seekTo(t,true);
}
$("markStart").onclick=()=>{$("start").value=inputTime(current());updateRange()};
$("markEnd").onclick=()=>{$("end").value=inputTime(current());adjustEnd()};
$("start").oninput=updateRange;$("maxDuration").oninput=updateRange;$("end").oninput=adjustEnd;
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
 if(!sourceId){el.textContent="Export unavailable: no local source file imported.";return}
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
 sourceDuration=0;local.removeAttribute("src");vertical.removeAttribute("src");local.load();vertical.load();
 $("sourceInfo").textContent="No local source · YouTube is preview-only";
 if(local.style.display==="block")showPlayer("empty");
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
 sourceId=data.source_id;sourceDuration=data.duration;
 sourceObjectUrl=URL.createObjectURL(file);
 updateExportReady();
 local.src=sourceObjectUrl;vertical.src=sourceObjectUrl;showPlayer("local");
 $("sourceInfo").textContent=file.name+" · "+stamp(sourceDuration);
 $("seek").max=String(sourceDuration);updateRange();renderTimeline();updatePreview();status("Owned video ready for preview and export");
 }catch(err){status(err.message,true)}
};
local.ontimeupdate=()=>{if(local.style.display==="block"){vertical.currentTime=local.currentTime;syncTime()}};
function syncTime(){
 if(previewEnd!==null && current()>=previewEnd-0.1){stopClipPreview();status("Clip preview finished")};
 const t=current(),max=effectiveDuration();$("timeLabel").textContent=stamp(t)+" / "+stamp(max);
 if(lastPlayerMode==="youtube"&&max>0&&$("timelineRuler").children.length===0)updateRuler();
 if(document.activeElement!==$("seek")){$("seek").max=String(max||1);$("seek").value=String(t)}
}
setInterval(syncTime,300);
async function exportOne(clip){
 if(!sourceId)return status("Import a matching video file you own at the top of the page first. YouTube embed playback cannot be exported.",true);
 if(busy)return;
 busy=true;$("exportClip").disabled=true;$("exportAll").disabled=true;
 status("Encoding "+clip.title+"…");
 try{
 const response=await fetch("/api/export",{method:"POST",headers:{"Content-Type":"application/json"},
 body:JSON.stringify({source_id:sourceId,start:clip.start,end:clip.end,max_seconds:clip.maxSeconds,quality:clip.quality,crop:clip.crop,caption:clip.caption,burn_caption:clip.burnCaption,name:clip.title})});
 if(!response.ok){let data={};try{data=await response.json()}catch{}throw Error(typeof data.detail==="string"?data.detail:("Export HTTP "+response.status+"; check FFmpeg and uploaded source"))}
 const blob=await response.blob(),url=URL.createObjectURL(blob),a=document.createElement("a");
 a.href=url;a.download=(clip.title.replace(/[^a-zA-Z0-9_-]/g,"-")||"clip")+".mp4";a.click();
 setTimeout(()=>URL.revokeObjectURL(url),30000);status("Export complete: "+a.download);
 }catch(err){status(err.message,true)}finally{busy=false;$("exportClip").disabled=false;$("exportAll").disabled=false}
}
$("exportClip").onclick=async()=>{const clip=clipFromForm();if(clip)await exportOne(clip)};
$("exportAll").onclick=async()=>{
 if(!sourceId)return status("Import an owned video first; YouTube previews cannot be exported.",true);
 if(!clips.length)return status("Add clips first",true);
 for(const clip of clips){
 // exportOne controls busy per clip, but browser may ask to allow multiple downloads.
 await exportOne(clip);
 }
};
window.addEventListener("beforeunload",()=>{if(sourceId)navigator.sendBeacon&&navigator.sendBeacon("/api/health")});
updateRange();updatePreview();updateExportReady();
