"""Keep Streamlit widgets in their own panels while arranging them in the browser."""
from base64 import b64encode
from io import BytesIO
from pathlib import Path
import re
from struct import iter_unpack
import streamlit as st
from PIL import Image, UnidentifiedImageError
WINDOWS = {'order': '下單台', 'credit': '信用交易', 'chart': '行情與 K 線', 'depth': '買賣五檔', 'account': '我的資產', 'ledger': '委託與成交', 'market': '全市場與新聞', 'research': '研究與匯出', 'history': 'CSV 歷史紀錄', 'image': '圖片'}
_HERE = Path(__file__).resolve().parent
_THEME_CSS = (_HERE / 'window_theme.css').read_text(encoding='utf-8')
_GLASS_CSS = (_HERE / 'window_glass.css').read_text(encoding='utf-8')
_controls = st.components.v2.component('afs_window_controls', html='<div data-afs-dock class="afs-dock"></div>', js=(_HERE / 'window_desk.js').read_text(encoding='utf-8'), isolate_styles=False)

def render_window_controls(compact):
    st.html(_HERE / 'window_desk.css')
    _controls(key='afs_window_controls', data={'windows': WINDOWS, 'compact': compact, 'showImage': st.session_state.get('afs_show_image', False), 'hideImageTitle': st.session_state.get('afs_hide_image_title', True)})
IMAGE_RATIOS = {'original': '原圖比例', 'square': '1:1', 'landscape': '4:3', 'wide': '16:9', 'portrait': '3:4'}

def _uploaded_image(label, key):
    upload = st.file_uploader(label, type=['png', 'jpg', 'jpeg', 'webp'], max_upload_size=5, key=key)
    if upload is None:
        return None
    payload = upload.getvalue()
    try:
        with Image.open(BytesIO(payload)) as source:
            mime = {'PNG': 'image/png', 'JPEG': 'image/jpeg', 'WEBP': 'image/webp'}.get(source.format)
            if mime is None:
                raise ValueError('不支援的圖片格式')
            if source.width * source.height > 16000000:
                st.warning('圖片解析度太大，請選擇 1,600 萬像素以內的圖片。')
                return None
            source.load()
            return (payload, mime, source.size)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        st.error('無法讀取圖片，請換一張 PNG、JPG 或 WebP。')
        return None

def background_controls():
    with st.expander('背景'):
        color = st.color_picker('工作台背景色', '#1A1A1F', key='afs_background_color')
        image = _uploaded_image('上傳背景圖片', key='afs_background_image')
        glass = st.toggle('液態玻璃', key='afs_liquid_glass', help='為工作台視窗、選單和播放列加入背景柔焦與亮邊。')
        dim = st.slider('背景圖片遮罩', 0, 100, 25, step=5, disabled=image is None, format='%d%%')
        opacity = st.slider('視窗底色不透明度', 66, 94, 80, step=2, format='%d%%', disabled=not glass and image is None and (color.upper() == '#1A1A1F'))
        return (color, image, dim, opacity, glass)

def _hex_color(color):
    return '#' + ''.join((f'{channel:02x}' for channel in color))

def _luminance(color):
    channels = [value / 255 for value in color]
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
    return sum((weight * value for weight, value in zip((0.2126, 0.7152, 0.0722), linear)))

def _blend(start, end, fraction):
    return tuple((round(a + (b - a) * fraction) for a, b in zip(start, end)))

@st.cache_data(max_entries=8, show_spinner=False)
def _wallpaper_color(payload, base):
    with Image.open(BytesIO(payload)) as uploaded:
        uploaded.thumbnail((96, 96))
        pixels = uploaded.convert('RGBA')
        sample = Image.new('RGBA', pixels.size, base + (255,))
        sample.alpha_composite(pixels)
    rgb = sample.convert('RGB')
    hsv = rgb.convert('HSV')
    groups = {}
    for (red, green, blue), (hue, saturation, value) in zip(iter_unpack('BBB', rgb.tobytes()), iter_unpack('BBB', hsv.tobytes())):
        bucket = (hue + 8) // 16 % 16 if saturation >= 50 and value >= 24 else 16 + value // 86
        totals = groups.setdefault(bucket, [0, 0, 0, 0])
        totals[0] += 1
        totals[1] += red
        totals[2] += green
        totals[3] += blue
    count, *channels = max(groups.values(), key=lambda group: group[0])
    return tuple((round(channel / count) for channel in channels))

def _workspace_palette(tone):
    light = _luminance(tone) >= 0.36
    neutral = (247, 248, 250) if light else (22, 24, 29)
    ink = (22, 28, 39) if light else (239, 242, 248)
    panel = _blend(neutral, tone, 0.31)
    raised = _blend(panel, ink, 0.08)
    accent = _blend(tone, ink, 0.58)
    return {'panel': _hex_color(panel), 'raised': _hex_color(raised), 'ink': _hex_color(ink), 'muted': _hex_color(_blend(ink, panel, 0.06)), 'edge': _hex_color(_blend(panel, accent, 0.3)), 'accent': _hex_color(accent), 'on-accent': '#ffffff' if _luminance(accent) < 0.179 else '#000000', 'selected': _hex_color(_blend(panel, accent, 0.19))}

def render_workspace_background(color, image, dim, opacity, glass):
    if not re.fullmatch('#[0-9a-fA-F]{6}', color):
        return
    if color.upper() == '#1A1A1F' and image is None and (not glass):
        return
    base = tuple(bytes.fromhex(color[1:]))
    tone = base
    image_css = ''
    if image is not None:
        payload, mime, _ = image
        tone = _wallpaper_color(payload, base)
        data = b64encode(payload).decode('ascii')
        shade = f'{color}{round(dim * 255 / 100):02x}'
        image_css = f'background-image: linear-gradient({shade}, {shade}), url("data:{mime};base64,{data}");background-size: cover; background-position: center; background-attachment: fixed;'
    palette = _workspace_palette(tone)
    tokens = ' '.join((f'--afs-theme-{name}: {value};' for name, value in palette.items()))
    st.html(f"""<style>\n      :root {{ --afs-theme-opacity: {int(opacity)}%; {tokens} }}\n      [data-testid="stAppViewContainer"] {{ background-color: {color}; {image_css} }}\n      {_THEME_CSS}\n      {(_GLASS_CSS if glass else '')}\n    </style>""")
    return palette

def image_controls():
    with st.expander('圖片'):
        st.toggle('顯示圖片視窗', key='afs_show_image')
        st.toggle('隱藏圖片視窗標題列', value=True, key='afs_hide_image_title')
        image = _uploaded_image('上傳圖片', key='afs_toolbar_image_upload')
        if image is None:
            return None
        payload, _, (original_width, original_height) = image
        original = st.toggle('原圖尺寸', key='afs_image_original_size', help=f'{original_width:,} × {original_height:,} px')
        size = st.slider('顯示寬度（px）', 48, 240, 96, 8, key='afs_image_width', disabled=original)
        ratio = st.selectbox('畫框比例', tuple(IMAGE_RATIOS), format_func=IMAGE_RATIOS.get, key='afs_image_ratio', disabled=original)
        return (payload, original_width if original else size, None if original else ratio)

def render_image_window(picture):
    if picture is None:
        st.caption('到「進階控制 → 圖片」上傳。')
        return
    payload, size, ratio = picture
    if ratio is None:
        with st.container(key='afs_image_native'):
            st.image(payload, width=size, alt='上傳的圖片')
        return
    with st.container(horizontal=True, horizontal_alignment='center'):
        with st.container(key=f'afs_image_{ratio}', width=size, gap=None):
            st.image(payload, width='stretch', alt='上傳的圖片')

def window_desk():
    windows = {}
    with st.container(key='afs_window_presets', gap=None):
        st.html('\n<div class="afs-layout-presets" role="group" aria-label="工作台版面">\n  <button type="button" data-afs-preset="custom" aria-pressed="true">自訂版面</button>\n  <button type="button" data-afs-preset="watch" aria-pressed="false">看盤模式</button>\n  <button type="button" data-afs-preset="trade" aria-pressed="false">下單模式</button>\n</div>\n')
    with st.container(key='afs_window_board'):
        for name, title in WINDOWS.items():
            with st.container(key=f'afs_window_{name}'):
                minimize = '<button type="button" data-afs-minimize-order aria-expanded="true" aria-label="最小化下單台" title="最小化下單台">−</button>' if name == 'order' else ''
                close = f'<button type="button" data-afs-hide="{name}" aria-label="收起{title}" title="收起視窗">×</button>' if name != 'image' else ''
                st.html(f'\n<div class="afs-window-title" data-afs-title="{name}">\n  <button type="button" class="afs-window-grip" data-afs-drag="{name}"\n          aria-label="移動{title}，也可按方向鍵移動" title="拖曳或按方向鍵移動">⠿</button>\n  <span class="afs-window-label" role="heading" aria-level="3" id="{name}" tabindex="-1">{title}</span>\n  {minimize}\n  <button type="button" class="afs-window-size" data-afs-size="{name}"\n          aria-label="放大{title}" title="放大視窗">□</button>\n  {close}\n</div>\n')
                windows[name] = st.container(key=f'afs_window_body_{name}', gap='xsmall')
                st.html(f'<button type="button" class="afs-resize" data-afs-resize="{name}" aria-label="調整{title}大小，也可按方向鍵" title="拖曳或按方向鍵調整大小">◢</button>')
    return windows
