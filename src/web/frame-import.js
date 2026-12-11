// Geometry is computed from the imported image, before rasterizing onto the player display.
function geometry(sw,sh,width,height,angle){
 const radians=angle*Math.PI/180;
 const c=Math.abs(Math.cos(radians)),s=Math.abs(Math.sin(radians));
 const fit=Math.min(width/(sw*c+sh*s),height/(sw*s+sh*c));
 const cover=Math.max((width*c+height*s)/sw,(width*s+height*c)/sh);
 return {fit,cover,radians};
}
export function fillPercent(sw,sh,width,height,angle){
 const {fit,cover}=geometry(sw,sh,width,height,angle);
 return Math.ceil(100*cover/fit-1e-8);
}
export function fittedImageLuminance(image,width,height,zoom=1,angle=0,offsetX=0,offsetY=0){
 const sw=image.displayWidth||image.width,sh=image.displayHeight||image.height;
 const {fit,radians}=geometry(sw,sh,width,height,angle);
 const canvas=new OffscreenCanvas(width,height);
 const ctx=canvas.getContext('2d',{willReadFrequently:true});
 let pixelArt=false;
 if(fit>=1 && sw*sh<=width*height){
  canvas.width=sw;canvas.height=sh;
  ctx.drawImage(image,0,0,sw,sh);
  const rgba=ctx.getImageData(0,0,sw,sh).data;
  pixelArt=true;
  for(let i=0;i<rgba.length;i+=4){
   if(!rgba[i+3])continue;
   const v=rgba[i];
   if(rgba[i+3]!==255||(v!==0&&v!==255)||rgba[i+1]!==v||rgba[i+2]!==v){pixelArt=false;break;}
  }
  canvas.width=width;canvas.height=height;
 }
 const scale=pixelArt&&zoom===1?Math.max(1,Math.floor(fit+1e-9)):fit*zoom;
 ctx.fillStyle='#000';ctx.fillRect(0,0,width,height);
 ctx.imageSmoothingEnabled=!pixelArt;ctx.imageSmoothingQuality='high';
 const w=Math.max(1,Math.round(sw*scale)),h=Math.max(1,Math.round(sh*scale));
 ctx.translate(width/2+offsetX,height/2+offsetY);ctx.rotate(radians);
 // Preserve the original integer placement at zero rotation on odd-sized artwork.
 ctx.drawImage(image,angle===0?Math.floor((width-w)/2)-width/2:-w/2,
                     angle===0?Math.floor((height-h)/2)-height/2:-h/2,w,h);
 const rgba=ctx.getImageData(0,0,width,height).data;
 return Uint8ClampedArray.from({length:width*height},(_,i)=>rgba[i*4]*.2126+rgba[i*4+1]*.7152+rgba[i*4+2]*.0722);
}

if(typeof DedicatedWorkerGlobalScope!=='undefined' && self instanceof DedicatedWorkerGlobalScope){
 self.onmessage=async ({data:{file,zoom,angle,offsetX,offsetY,withPoster}})=>{
  try{
   const send=async(image,index,total)=>{
    const grey=fittedImageLuminance(image,128,32,zoom,angle,offsetX,offsetY);
    const poster=withPoster&&index===0?await createImageBitmap(image):null;
    self.postMessage({grey,poster,duration:Math.max(1,image.duration||100000),index,total},poster?[grey.buffer,poster]:[grey.buffer]);
   };
   if(file.type==='image/gif'||/\.gif$/i.test(file.name)){
    const header=new DataView(await file.slice(0,10).arrayBuffer());
    if(header.byteLength<10)throw new Error('Incomplete GIF header.');
    const width=header.getUint16(6,true),height=header.getUint16(8,true);
    if(width*height>32*1024*1024)throw new Error(`GIF is ${width} × ${height}. Resize it before importing.`);
    if(!self.ImageDecoder)throw new Error('GIF decoding is unavailable in this runtime.');
    const decoder=new ImageDecoder({data:file.stream(),type:'image/gif',preferAnimation:true});
    try{
     await decoder.tracks.ready;
     // Stream frames as they arrive, even before the decoder knows the final count.
     for(let index=0;;index++){
      const total=decoder.tracks.selectedTrack.frameCount;
      if(decoder.complete && index>=total)break;
      let result;
      try{result=await decoder.decode({frameIndex:index});}
      catch(error){if(error.name==='RangeError'&&decoder.complete&&index===decoder.tracks.selectedTrack.frameCount)break;throw error;}
      try{
       if(index>=65535-240)throw new Error('GIF exceeds the player frame directory. Trim the animation before importing.');
       await send(result.image,index,decoder.complete?decoder.tracks.selectedTrack.frameCount:null);
      }finally{result.image.close();}
     }
    }finally{decoder.close();}
   }else{
    const image=await createImageBitmap(file);
    try{await send(image,0,1);}finally{image.close();}
   }
   self.postMessage({done:true});
  }catch(error){self.postMessage({error:error.message||'Image could not be decoded.'});}
 };
}
