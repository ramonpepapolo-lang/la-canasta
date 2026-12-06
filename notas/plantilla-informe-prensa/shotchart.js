const {chromium}=require('playwright');(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:794,height:1123},deviceScaleFactor:2});
await p.goto('file://'+process.argv[2]+'/web-es.html');await p.waitForTimeout(600);const c=await p.$('.chart');await c.screenshot({path:process.argv[2]+'/2026-11-grafico.png'});await b.close();})();
