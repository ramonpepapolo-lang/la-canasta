const {chromium}=require('playwright');(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:794,height:1123},deviceScaleFactor:2});
await p.goto('file://'+process.argv[2]+'/'+(process.argv[3]||'comunicado')+'.html');await p.waitForTimeout(800);
const over=await p.evaluate(()=>document.body.scrollHeight);console.log('height',over);
await p.screenshot({path:process.argv[2]+'/'+(process.argv[3]||'comunicado')+'.png'});await p.pdf({path:process.argv[2]+'/'+(process.argv[4]||'La-Canasta-noviembre-2026')+'.pdf',format:'A4',printBackground:true,preferCSSPageSize:true});await b.close();})();
