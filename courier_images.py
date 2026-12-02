"""Bounded JPEG/PNG decoding. Re-encode oriented pixels; retain no EXIF/GPS."""
import io,hashlib,warnings
from PIL import Image,ImageOps
from fastapi import HTTPException
MAX_UPLOAD=12_000_000
MAX_OUTPUT=5_000_000

def _normalize_local(raw,rotation=0,maximum=MAX_OUTPUT):
    if type(rotation) is not int or rotation not in [0,90,180,270,-90]:raise HTTPException(422,'Choose a quarter-turn rotation')
    if not raw or len(raw)>MAX_UPLOAD:raise HTTPException(422,'Choose a JPEG/PNG image up to 12 MB')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as source:
                if source.format not in {'JPEG','PNG'} or source.width*source.height>40_000_000:raise ValueError()
                source.verify()
            with Image.open(io.BytesIO(raw)) as source:
                oriented=ImageOps.exif_transpose(source)
                if oriented.mode in {'RGBA','LA'} or 'transparency' in oriented.info:
                    rgba=oriented.convert('RGBA');image=Image.new('RGB',rgba.size,'white');image.paste(rgba,mask=rgba.getchannel('A'))
                else:image=oriented.convert('RGB')
                if rotation:image=image.rotate(-rotation,expand=True)
                # No forced downscaling: protect printed tracking/barcode readability.
                for quality in [95,90,85]:
                    out=io.BytesIO();image.save(out,'JPEG',quality=quality,optimize=True)
                    result=out.getvalue()
                    if len(result)<=maximum:return result,hashlib.sha256(result).hexdigest(),image.width,image.height
                raise HTTPException(422,'Image exceeds 5 MB at readable quality; crop or retake the slip')
    except HTTPException:raise
    except Exception:raise HTTPException(422,'Invalid, oversized or unsupported JPEG/PNG image') from None


def normalize(raw,rotation=0,maximum=MAX_OUTPUT):
    """Run the decoder with no credentials and hard CPU/memory/time limits."""
    import subprocess,sys,json,os,tempfile
    from pathlib import Path
    if type(maximum) is not int or not 0<maximum<=MAX_OUTPUT:raise HTTPException(422,'Configured image size limit is invalid')
    if not raw or len(raw)>MAX_UPLOAD:raise HTTPException(422,'Choose a JPEG/PNG image up to 12 MB')
    if type(rotation) is not int or rotation not in [0,90,180,270,-90]:raise HTTPException(422,'Choose a quarter-turn rotation')
    environment={'PATH':'/usr/bin:/bin'}
    if os.environ.get('LD_LIBRARY_PATH'):environment['LD_LIBRARY_PATH']=os.environ['LD_LIBRARY_PATH']
    try:
        with tempfile.TemporaryFile() as private_output:
            subprocess.run([sys.executable,'-I',str(Path(__file__).resolve()),str(rotation),str(maximum)],input=raw,stdout=private_output,stderr=subprocess.DEVNULL,timeout=15,check=True,env=environment)
            private_output.seek(0);encoded=private_output.read(MAX_OUTPUT+1025)
        if len(encoded)>MAX_OUTPUT+1024:raise ValueError()
        header,output=encoded.split(b'\n',1);data=json.loads(header)
        if hashlib.sha256(output).hexdigest()!=data['sha256']:raise ValueError()
        return output,data['sha256'],data['width'],data['height']
    except Exception:raise HTTPException(422,'Invalid/oversized JPEG or PNG, or image cannot fit the configured media limit at readable quality. Retake or crop the slip.') from None

if __name__=='__main__':
    import sys,resource,json
    resource.setrlimit(resource.RLIMIT_FSIZE,(MAX_OUTPUT+1024,MAX_OUTPUT+1024));resource.setrlimit(resource.RLIMIT_CPU,(10,10));resource.setrlimit(resource.RLIMIT_AS,(768*1024*1024,768*1024*1024))
    try:
        raw=sys.stdin.buffer.read(MAX_UPLOAD+1);out,sha,width,height=_normalize_local(raw,int(sys.argv[1]),int(sys.argv[2]));sys.stdout.buffer.write(json.dumps({'sha256':sha,'width':width,'height':height}).encode()+b'\n'+out)
    except Exception:raise SystemExit(2)
