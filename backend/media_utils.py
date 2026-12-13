"""Restricted media formats for the private development deployment."""
import re
from io import BytesIO
from PIL import Image, UnidentifiedImageError

MiB = 1024 * 1024
LIMITS = {'image/jpeg': 5*MiB, 'image/png': 5*MiB, 'image/webp': 5*MiB,
          'video/mp4': 20*MiB, 'video/webm': 20*MiB,
          'audio/mpeg': 5*MiB, 'audio/mp4': 5*MiB, 'audio/ogg': 5*MiB, 'audio/webm': 5*MiB}
EXTENSIONS = {'image/jpeg':'jpg','image/png':'png','image/webp':'webp','video/mp4':'mp4','video/webm':'webm','audio/mpeg':'mp3','audio/mp4':'m4a','audio/ogg':'ogg','audio/webm':'webm'}


def validate_media(kind, data):
    if kind not in LIMITS or not data:
        raise ValueError('Unsupported or empty media')
    if len(data)>LIMITS[kind]:
        raise OverflowError('Media exceeds size limit')
    if kind.startswith('image/'):
        expected={'image/jpeg':'JPEG','image/png':'PNG','image/webp':'WEBP'}[kind]
        try:
            with Image.open(BytesIO(data), formats=[expected]) as im:
                if im.width*im.height>16_000_000 or getattr(im,'is_animated',False):
                    raise ValueError('Image too large or animated')
                im.verify()
        except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValueError('Invalid image') from exc
        return
    if kind.endswith('/mp4'):
        valid=len(data)>=16 and data[4:8]==b'ftyp' and data[8:12] in (b'isom',b'iso2',b'iso5',b'iso6',b'mp41',b'mp42',b'avc1',b'M4A ',b'M4V ',b'dash')
    elif kind.endswith('/webm'):
        valid=data.startswith(b'\x1a\x45\xdf\xa3') and b'webm' in data[:4096]
    elif kind=='audio/ogg':
        valid=data.startswith(b'OggS') and (b'OpusHead' in data[:4096] or b'\x01vorbis' in data[:4096])
    else:
        valid=len(data)>=4 and (data.startswith(b'ID3') or (data[0]==255 and data[1]&0xe0==0xe0))
    if not valid:
        raise ValueError('File signature does not match the supported media type')


def byte_range(header, size):
    """Inclusive single byte range. None indicates a full response."""
    if not header: return None
    m=re.fullmatch(r'bytes=(\d{0,12})-(\d{0,12})',header)
    if not m or not any(m.groups()) or size<=0: raise ValueError('Invalid byte range')
    a,b=m.groups()
    if not a:
        if int(b)==0: raise ValueError('Invalid suffix')
        return max(0,size-int(b)),size-1
    start=int(a); end=min(int(b),size-1) if b else size-1
    if start>=size or end<start: raise ValueError('Invalid byte range')
    return start,end
