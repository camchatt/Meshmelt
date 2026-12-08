async function release(){
 try {
  const response=await fetch(new URL('./release.json',document.baseURI));if(!response.ok)throw Error('Release metadata unavailable');
  const data=await response.json(),item=data.files?.windows;
  if(item?.available&&new URL(item.url,document.baseURI).origin===location.origin){const file=await fetch(item.url,{method:'HEAD',cache:'no-store'});const bytes=Number(file.headers.get('content-length'));if(!file.ok||(bytes&&bytes!==item.bytes))item.available=false;}
  for(const link of document.querySelectorAll('.download-link')){
   if(item?.available&&item.url){link.href=item.url;link.classList.remove('disabled');link.removeAttribute('aria-disabled');link.textContent='Download free for Windows';}else{link.href='#download';link.classList.add('disabled');link.setAttribute('aria-disabled','true');link.textContent='Download being prepared';}
  }
  const detail=document.querySelector('#release-detail');if(detail)detail.textContent=item?.available?`Preview ${data.version} | Windows x64 | ${(item.bytes/1048576).toFixed(1)} MiB ZIP`:'The latest preview download is being prepared.';
  const checksum=document.querySelector('.checksum'),sha=document.querySelector('#release-sha');if(checksum&&sha&&item?.available&&item.sha256){checksum.hidden=false;sha.textContent=item.sha256;}
  document.querySelectorAll('[data-release-version]').forEach(el=>el.textContent=data.version);
  for(const link of document.querySelectorAll('[data-release-file]')){const file=data.files?.[link.dataset.releaseFile];if(file?.available&&file.url){link.href=file.url;link.removeAttribute('aria-disabled');}else{link.removeAttribute('href');link.setAttribute('aria-disabled','true');}}
  const run=data.recordedRun;if(run){for(const id of ['latest-total-time','recorded-time-cell']){const el=document.getElementById(id);if(el)el.textContent=run.displayTime;}const build=document.getElementById('recorded-build-cell');if(build)build.textContent=run.build;}
  const sources=data.files?.sources,sourceDetail=document.querySelector('#sources-detail');if(sourceDetail&&sources?.available)sourceDetail.textContent=`Already included in the Windows ZIP. Optional separate dependency source: ${(sources.bytes/1048576).toFixed(1)} MiB.`;
 }catch{const detail=document.querySelector('#release-detail');if(detail)detail.textContent='Download details could not be loaded. Please refresh.';}
}
document.querySelectorAll('.download-link').forEach(link=>link.addEventListener('click',event=>{if(link.getAttribute('aria-disabled')==='true')event.preventDefault();}));
document.querySelector('#copy-sha')?.addEventListener('click',async event=>{const button=event.currentTarget;try{await navigator.clipboard.writeText(document.querySelector('#release-sha').textContent);button.textContent='Copied';}catch{button.textContent='Select the checksum to copy';}});void release();

// A comparison of recorded geometry; this never uploads or converts a file.
const comparisonRange=document.getElementById('comparison-range');
const comparisonDrawing=document.getElementById('comparison-drawing');
function updateComparison(raw){
 const value=Math.max(0,Math.min(100,Number(raw)||0)),x=value*7;
 comparisonRange.value=String(value);
 comparisonRange.setAttribute('aria-valuetext',`${Math.round(value)}% mesh, ${Math.round(100-value)}% solid`);
 document.getElementById('comparison-clip').setAttribute('width',String(x));
 for(const attr of ['x1','x2'])document.getElementById('comparison-divider').setAttribute(attr,String(x));
 document.getElementById('comparison-grip').setAttribute('cx',String(x));
 document.getElementById('comparison-grip-lines').setAttribute('d',`M${x-4} 226v12M${x+4} 226v12`);
}
comparisonRange?.addEventListener('input',()=>updateComparison(comparisonRange.value));
let comparisonDragging=false;
function comparisonPointer(event){const rect=comparisonDrawing.getBoundingClientRect();updateComparison((event.clientX-rect.left)/rect.width*100);}
comparisonDrawing?.addEventListener('pointerdown',event=>{if(event.button!==0)return;comparisonDragging=true;comparisonDrawing.setPointerCapture(event.pointerId);comparisonPointer(event);});
comparisonDrawing?.addEventListener('pointermove',event=>{if(comparisonDragging)comparisonPointer(event);});
for(const type of ['pointerup','pointercancel'])comparisonDrawing?.addEventListener(type,()=>{comparisonDragging=false;});
