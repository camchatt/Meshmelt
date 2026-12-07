"""Verify that the executable embeds the approved multi-resolution ICO pixels."""
from pathlib import Path
import argparse,hashlib,json,struct
import pefile

def verify(exe,icon):
    icon=Path(icon);raw=icon.read_bytes();reserved,kind,count=struct.unpack_from('<HHH',raw)
    assert (reserved,kind)==(0,1) and count>0
    frames=[];sizes=[]
    for i in range(count):
        width,height,_,_,_,_,length,offset=struct.unpack_from('<BBBBHHII',raw,6+16*i)
        frames.append(raw[offset:offset+length]);sizes.append((width or 256,height or 256))
    pe=pefile.PE(str(exe));embedded=[];groups=0
    for entry in pe.DIRECTORY_ENTRY_RESOURCE.entries:
        if entry.id==3:
            for image in entry.directory.entries:
                for lang in image.directory.entries:
                    data=lang.data.struct;embedded.append(pe.get_data(data.OffsetToData,data.Size))
        elif entry.id==14:
            groups+=len(entry.directory.entries)
    digest=lambda b:hashlib.sha256(b).hexdigest()
    assert sorted(map(digest,frames))==sorted(map(digest,embedded)), 'Embedded icon frames differ from approved ICO'
    assert {x for x,y in sizes if x==y}=={16,24,32,48,64,128,256},sizes
    assert groups>0
    return {'passed':True,'icon':icon.name,'ico_sha256':digest(raw),'embedded_frames':len(embedded),'sizes':[x for x,y in sorted(sizes)],'pixel_payloads_match':True,'group_icon_resources':groups}

if __name__=='__main__':
    p=argparse.ArgumentParser(__doc__);p.add_argument('exe',type=Path);p.add_argument('icon',type=Path);p.add_argument('--output',type=Path);a=p.parse_args();result=verify(a.exe,a.icon)
    if a.output:a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))
