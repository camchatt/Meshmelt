async function release(){try{const response=await fetch('/release.json');if(!response.ok)throw Error();const data=await response.json();const item=data.files.windows;for(const link of document.querySelectorAll('.download-link')){if(item.available){link.href=item.url;link.classList.remove('disabled');link.removeAttribute('aria-disabled');link.textContent='Download free for Windows';}}document.querySelector('#release-detail').textContent=item.available?`Version ${data.version} preliminary | Windows x64 | ${(item.bytes/1048576).toFixed(1)} MiB ZIP`:'The Windows preview is being prepared. Please check back shortly.';if(item.available && item.sha256){document.querySelector('.checksum').hidden=false;document.querySelector('#release-sha').textContent=item.sha256;}if(data.coffeeUrl&&document.querySelector('#coffee-link')){const coffee=document.querySelector('#coffee-link');coffee.href=data.coffeeUrl;coffee.hidden=false;document.querySelector('#coffee-pending').hidden=true;}const sources=data.files.sources;const detail=document.querySelector('#sources-detail');if(detail&&sources?.available){detail.textContent=`Already included in the Windows ZIP. Optional separate source archive: ${(sources.bytes/1048576).toFixed(1)} MiB.`;}}catch{document.querySelector('#release-detail').textContent='Release details could not be loaded. Please refresh shortly.';}}
document.querySelectorAll('.download-link').forEach(link=>link.addEventListener('click',event=>{if(link.getAttribute('aria-disabled')==='true')event.preventDefault();}));document.querySelector('#copy-sha')?.addEventListener('click',async event=>{const button=event.currentTarget;try{await navigator.clipboard.writeText(document.querySelector('#release-sha').textContent);button.textContent='Copied';}catch{button.textContent='Select the checksum to copy';}});void release();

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
