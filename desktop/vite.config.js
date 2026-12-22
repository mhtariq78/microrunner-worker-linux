import { defineConfig } from 'vite'; import vue from '@vitejs/plugin-vue';
import {execFileSync} from 'node:child_process';
const buildId=(()=>{
 const supplied=process.env.MICRORUNNER_UI_BUILD_ID;
 if(supplied && /^[a-z0-9-]{1,32}$/.test(supplied)) return supplied;
 try{return execFileSync('git',['rev-parse','--short=10','HEAD'],{encoding:'utf8',stdio:['ignore','pipe','ignore']}).trim();}
 catch{return '';}
})();
export default defineConfig({plugins:[vue()],define:{__WORKER_BUILD_ID__:JSON.stringify(buildId)},server:{host:'127.0.0.1',port:1420,strictPort:true},clearScreen:false});
