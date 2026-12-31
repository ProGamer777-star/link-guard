/* Optional local ZIP directory inventory; never decompresses, extracts, executes,
 * or transmits archive bytes. Strict size/count bounds precede directory reads.
 * This is metadata inspection, not a content scan or an antivirus verdict. */
'use strict';
const MAX_INPUT=4*1024**3, MAX_DIRECTORY=8*1024**2, MAX_ENTRIES=8192;
const MAX_TAIL=22+65535;
const ARCHIVE_EXTENSIONS=new Set(['zip','rar','7z','tar','gz','tgz','bz2','tbz','tbz2','xz','txz','cab','iso','apk','jar']);
const EXECUTABLE_EXTENSIONS=new Set(['exe','dll','scr','msi','com','bat','cmd','ps1','vbs','vbe','js','jse','wsf','wsh','jar','apk','sh','app','so','dylib','lnk','hta','py','rb','lua']);
class InventoryError extends Error {constructor(code){super(code);this.code=code}}
const fail=code=>{throw new InventoryError(code)};
function safeAdd(a,b){if(!Number.isSafeInteger(a)||!Number.isSafeInteger(b)||a<0||b<0||a>Number.MAX_SAFE_INTEGER-b)return null;return a+b}
function read64(view,at){const lo=view.getUint32(at,true),hi=view.getUint32(at+4,true);return hi<=0x1fffff?hi*0x100000000+lo:null}
async function readRange(file,start,length){
  const end=safeAdd(start,length);
  if(end===null||end>file.size||length>MAX_DIRECTORY)fail('invalid_metadata');
  const raw=await file.slice(start,end).arrayBuffer();
  if(raw.byteLength!==length)fail('read_failed');
  return new DataView(raw);
}
function findEnd(tail){
  let found=-1;
  for(let i=tail.byteLength-22;i>=0;i--){
    if(tail.getUint32(i,true)===0x06054b50&&i+22+tail.getUint16(i+20,true)===tail.byteLength){
      if(found!==-1)fail('invalid_metadata');found=i;
    }
  }
  if(found===-1)fail('not_zip');return found;
}
async function directoryInfo(file){
  const tailStart=Math.max(0,file.size-MAX_TAIL);
  const tail=await readRange(file,tailStart,file.size-tailStart),i=findEnd(tail),endAt=tailStart+i;
  const disk=tail.getUint16(i+4,true),directoryDisk=tail.getUint16(i+6,true),diskEntries=tail.getUint16(i+8,true),entryCount=tail.getUint16(i+10,true);
  const size=tail.getUint32(i+12,true),offset=tail.getUint32(i+16,true);
  const zip64=disk===0xffff||directoryDisk===0xffff||diskEntries===0xffff||entryCount===0xffff||size===0xffffffff||offset===0xffffffff;
  // ZIP64 writers may include a well-formed ZIP64 record and locator even when
  // these legacy fields still fit and contain their exact values. If the
  // ordinary directory ends exactly at EOCD, keep the simple two-read path.
  if(!zip64&&safeAdd(offset,size)===endAt){
    if(disk!==0||directoryDisk!==0||diskEntries!==entryCount)fail('unsupported_multidisk');
    return {entryCount,size,offset,directoryEnd:endAt};
  }
  if(endAt<20)fail(zip64?'invalid_metadata':'unsupported_layout');
  const locator=await readRange(file,endAt-20,20);
  if(locator.getUint32(0,true)!==0x07064b50)fail(zip64?'invalid_metadata':'unsupported_layout');
  if(locator.getUint32(4,true)!==0||locator.getUint32(16,true)!==1)fail('unsupported_multidisk');
  const recordAt=read64(locator,8);
  if(recordAt===null||recordAt>endAt-20-56)fail('invalid_metadata');
  const record=await readRange(file,recordAt,56);
  if(record.getUint32(0,true)!==0x06064b50)fail('invalid_metadata');
  const recordSize=read64(record,4);
  if(recordSize===null||recordSize<44||safeAdd(recordAt,12+recordSize)!==endAt-20)fail('invalid_metadata');
  if(record.getUint32(16,true)!==0||record.getUint32(20,true)!==0)fail('unsupported_multidisk');
  const entriesOnDisk=read64(record,24),total=read64(record,32),cdSize=read64(record,40),cdOffset=read64(record,48);
  if([entriesOnDisk,total,cdSize,cdOffset].includes(null))fail('limit');
  if(entriesOnDisk!==total)fail('unsupported_multidisk');
  if((disk!==0&&disk!==0xffff)||(directoryDisk!==0&&directoryDisk!==0xffff)||
     (diskEntries!==0xffff&&diskEntries!==total)||(entryCount!==0xffff&&entryCount!==total)||
     (size!==0xffffffff&&size!==cdSize)||(offset!==0xffffffff&&offset!==cdOffset))fail('invalid_metadata');
  return {entryCount:total,size:cdSize,offset:cdOffset,directoryEnd:recordAt};
}
function suffix(bytes,at,length){
  const end=at+length;let dot=-1;
  for(let i=end-1;i>=at;i--){
    const c=bytes[i];if(c===47||c===92)break;if(c===46){dot=i;break;}
  }
  if(dot<at||dot===end-1||end-dot>12)return '';
  let result='';for(let i=dot+1;i<end;i++){const c=bytes[i];if(c<33||c>126)return '';result+=String.fromCharCode(c)}return result.toLowerCase();
}
function entrySizes(view,at,extraAt,extraLen){
  let compressed=view.getUint32(at+20,true),expanded=view.getUint32(at+24,true),offset=view.getUint32(at+42,true),disk=view.getUint16(at+34,true);
  const needs=[expanded===0xffffffff,compressed===0xffffffff,offset===0xffffffff,disk===0xffff];
  if(!needs.some(Boolean))return {compressed,expanded,offset,disk};
  const extraEnd=extraAt+extraLen;let pos=extraAt;let seen=false;
  while(pos+4<=extraEnd){
    const tag=view.getUint16(pos,true),length=view.getUint16(pos+2,true);pos+=4;if(pos+length>extraEnd)fail('invalid_metadata');
    if(tag===1){
      if(seen)fail('invalid_metadata');seen=true;let cur=pos;
      function take(n){if(cur+n>pos+length)fail('invalid_metadata');const value=n===8?read64(view,cur):view.getUint32(cur,true);cur+=n;return value}
      if(needs[0])expanded=take(8);
      if(needs[1])compressed=take(8);
      if(needs[2])offset=take(8);
      if(needs[3])disk=take(4);
    }
    pos+=length;
  }
  if(pos!==extraEnd)fail('invalid_metadata');
  if(!seen)fail('invalid_metadata');return {compressed,expanded,offset,disk};
}
async function inspectZipInventory(file){
  if(!file||typeof file.slice!=='function'||!Number.isSafeInteger(file.size)||file.size<22||file.size>MAX_INPUT)fail('invalid_file');
  const info=await directoryInfo(file);
  if(info.entryCount>MAX_ENTRIES||info.size>MAX_DIRECTORY)fail('limit');
  if((info.entryCount===0)!==(info.size===0)||info.entryCount*46>info.size||safeAdd(info.offset,info.size)!==info.directoryEnd)fail('unsupported_layout');
  const view=await readRange(file,info.offset,info.size),bytes=new Uint8Array(view.buffer,view.byteOffset,view.byteLength);
  const inventory={entries:0,files:0,directories:0,declaredCompressedBytes:0,declaredExpandedBytes:0,
    encryptedEntries:0,nestedByExtension:0,executableByExtension:0,unknownSizeEntries:0,metadataComplete:true};
  let at=0;
  for(let n=0;n<info.entryCount;n++){
    if(at+46>view.byteLength||view.getUint32(at,true)!==0x02014b50)fail('invalid_metadata');
    const flag=view.getUint16(at+8,true),nameLen=view.getUint16(at+28,true),extraLen=view.getUint16(at+30,true),commentLen=view.getUint16(at+32,true);
    const nameAt=at+46,extraAt=nameAt+nameLen,next=extraAt+extraLen+commentLen;
    if(nameLen===0||next>view.byteLength)fail('invalid_metadata');
    const {compressed,expanded,offset,disk}=entrySizes(view,at,extraAt,extraLen);
    if(disk!==0)fail('unsupported_multidisk');
    if(offset===null||offset>=info.offset||compressed!==null&&(compressed>file.size||safeAdd(offset,compressed)===null||offset+compressed>info.offset))fail('invalid_metadata');
    inventory.entries++;
    const directory=bytes[nameAt+nameLen-1]===47||bytes[nameAt+nameLen-1]===92||(view.getUint32(at+38,true)&0x10)!==0;
    if(directory)inventory.directories++;
    else{
      inventory.files++;
      const ext=suffix(bytes,nameAt,nameLen);if(ARCHIVE_EXTENSIONS.has(ext))inventory.nestedByExtension++;if(EXECUTABLE_EXTENSIONS.has(ext))inventory.executableByExtension++;
    }
    if(flag&1)inventory.encryptedEntries++;
    if(compressed===null||expanded===null)inventory.unknownSizeEntries++;
    inventory.declaredCompressedBytes=safeAdd(inventory.declaredCompressedBytes,compressed);
    inventory.declaredExpandedBytes=safeAdd(inventory.declaredExpandedBytes,expanded);
    at=next;
  }
  if(at!==view.byteLength)fail('unsupported_layout');
  inventory.metadataComplete=inventory.unknownSizeEntries===0&&inventory.declaredCompressedBytes!==null&&inventory.declaredExpandedBytes!==null;
  return inventory;
}
if(typeof self!=='undefined'&&typeof self.postMessage==='function'&&typeof document==='undefined'){
  let busy=false;
  self.onmessage=async e=>{
    if(busy)return;busy=true;
    try{const inventory=await inspectZipInventory(e.data?.file);self.postMessage({ok:true,inventory})}
    catch(error){self.postMessage({ok:false,code:error instanceof InventoryError?error.code:'read_failed'})}
    finally{busy=false}
  };
}
if(typeof module!=='undefined'&&module.exports)module.exports={inspectZipInventory};
