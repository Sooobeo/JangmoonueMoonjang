import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath, pathToFileURL} from "node:url";
const here=path.dirname(fileURLToPath(import.meta.url));
const out=path.dirname(here);
const rt=path.join(os.homedir(),".cache/codex-runtimes/codex-primary-runtime/dependencies");
process.env.RUNTIME_NODE_MODULES=path.join(rt,"node/node_modules");
const skill=path.join(os.homedir(),".codex/plugins/cache/openai-primary-runtime/presentations/26.1123.11515/skills/presentations");
const {Presentation,PresentationFile}=await import(pathToFileURL(path.join(rt,"node/node_modules/@oai/artifact-tool/dist/artifact_tool.mjs")).href);
const records=JSON.parse(await fs.readFile(path.join(here,"slides.json"),"utf8"));
const target=path.join(out,"발표");
const build=path.join(os.tmpdir(),"ipo-triz-delivery", "slides");
await fs.mkdir(target,{recursive:true});await fs.mkdir(build,{recursive:true});
const p=Presentation.create({slideSize:{width:1280,height:720}});
const blue="#21485D",ink="#172F40",teal="#07675D",mint="#AEE3D0",pale="#E9F3F0",dark="#112F3E",grey="#526979",paper="#FAFBF9";
function rect(sl,x,y,w,h,fill){return sl.shapes.add({geometry:"rect",position:{left:x,top:y,width:w,height:h},fill,line:{fill:"none",width:0}})}
function txt(sl,x,y,w,h,value,size,color=ink,bold=false){
 const t=sl.shapes.add({geometry:"textbox",position:{left:x,top:y,width:w,height:h},fill:"none",line:{fill:"none",width:0}});
 t.text=value;t.text.style={typeface:"Malgun Gothic",fontSize:size,bold,color,insets:0,verticalAlignment:"top",wrap:"square"};return t;
}
for(const [n,r] of records.entries()){
 const sl=p.slides.add();sl.background.fill=r.kind==="cover"?dark:paper;
 if(r.kind==="cover"){
  rect(sl,0,0,18,720,"#72C4B4");txt(sl,86,82,1110,45,r.tag,23,mint,true);
  txt(sl,83,186,1100,160,"공모가 심사에서 한 가지만\n먼저 확인한다면",61,"#FFFFFF",true);
  txt(sl,88,428,1100,91,r.lead,32,"#C5DCD9");txt(sl,88,605,1100,54,"최초 증권신고서 · 근거 변경 시험 · 심사 질문의 우선순위",21,mint);
 } else {
  txt(sl,65,52,1160,71,r.title,42,ink,true);
  txt(sl,68,144,1134,77,r.lead,25,grey);
  rect(sl,68,225,1138,2,"#B4CBC8");
  if(r.kind==="compare"){
   r.rows.forEach(([who,head,body],i)=>{
    const x=68+581*i;rect(sl,x,264,553,329,i?pale:"#E9F0F3");
    txt(sl,x+28,291,503,48,who,23,teal,true);txt(sl,x+28,358,503,54,head,32,ink,true);
    txt(sl,x+28,438,494,125,body,24,blue);
   });
  }else if(r.kind==="bars"){
   r.rows.forEach(([label,num,s],i)=>{
    const y=267+i*80;txt(sl,70,y+1,395,47,label,24,ink,true);
    rect(sl,483,y+7,547,28,"#DFE8E7");rect(sl,483,y+7,547*num/8,28,i===2?teal:blue);
    txt(sl,1060,y-2,130,47,s,26,teal,true);
   });
  }else if(r.kind==="example"){
   r.rows.forEach(([label,value,body],i)=>{
    const x=68+389*i;rect(sl,x,266,356,310,i===2?"#DCEFE7":"#E8EEF1");
    txt(sl,x+21,300,320,40,label,24,blue,true);txt(sl,x+21,367,320,77,value,49,teal,true);
    txt(sl,x+21,485,321,80,body,22,grey);
   });
  }else{
   r.rows.forEach(([id,head,body],i)=>{
    const y=256+i*118;rect(sl,68,y,5,87,i===1?"#679B9F":teal);
    txt(sl,91,y+1,1100,39,head,26,ink,true);txt(sl,92,y+46,1105,60,body,22,grey);
   });
  }
  txt(sl,68,661,900,32,"공모가 산정 근거 검토 연구",17,grey);
  txt(sl,1110,654,99,39,String(n+1).padStart(2,"0")+" / "+String(records.length).padStart(2,"0"),18,grey);
 }
 sl.speakerNotes.text=r.notes+"\n\n출처 "+r.src;
 const png=await p.export({slide:sl,format:"png",scale:1});
 await fs.writeFile(path.join(build,"s"+(n+1)+".png"),new Uint8Array(await png.arrayBuffer()));
}
const outline="# 공모가 검토 AI 연구 발표 구성과 발표 대본\n\n공모가와 인공지능 평가를 처음 접하는 청중을 위한 약 9분 발표다. 첫 장에서 심사자의 시간 제약을 설명한 뒤, 가상 계산과 실제 공시 사례를 차례로 보여 준다. 화면에는 한 가지 메시지를 남기고 아래 문장을 발표자 노트로 쓴다.\n\n"+records.map((r,i)=>"## "+(i+1)+"장 "+r.title+"\n\n"+r.lead+"\n\n"+r.rows.map(v=>"- "+v.filter((a,j)=>!(r.kind==='steps' && j===0)).join(" · ")).join("\n")+"\n\n**발표 대본**\n\n"+r.notes+" [근거]("+r.src+")").join("\n\n")+"\n";
await fs.writeFile(path.join(target,"발표_구성과_대본.md"),outline);
const draft=path.join(build,"draft.pptx");await(await PresentationFile.exportPptx(p)).save(draft);
const {finalizePresentation}=await import(pathToFileURL(path.join(skill,"container_tools/artifact_tool_utils.mjs")).href);
const finalDir=path.join(build,"validated");
await fs.mkdir(finalDir,{recursive:true});
const run=Date.now();
const approved=path.join(finalDir,"final-"+run+".pptx");
const receipt=path.join(build,"validation-"+run+".json");
await finalizePresentation({workspaceDir:build,candidatePath:draft,finalPath:approved,pythonExecutable:path.join(rt,"python/python.exe"),
 integrityValidatorPath:path.join(skill,"container_tools/inspect_presentation_package_integrity.py"),layoutValidatorPath:path.join(skill,"container_tools/inspect_presentation_layout_geometry.py"),
 layoutArgs:["--expected-slide-size-emu","12192000,6858000","--validate-heading-fit"],explicitTotalSlideCount:records.length,
 fontPolicy:{basis:"design",families:["Malgun Gothic"]},verifyArtifactToolImport:true,receiptPath:receipt});
await fs.copyFile(approved,path.join(target,"공모가_검토_AI_연구발표.pptx"));
await fs.copyFile(receipt,path.join(here,"slides_validation.json"));

