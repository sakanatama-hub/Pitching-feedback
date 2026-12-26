import hashlib
import streamlit as st
import pandas as pd
import numpy as np
import json
import plotly.express as px
import plotly.graph_objects as go
from datetime import date, timedelta
import re
import os
import io
import requests
import time
import base64
import html
import random
import unicodedata
import urllib.parse
from PIL import Image, ImageOps

# --- 1. ページ設定 ---
st.set_page_config(layout="wide", page_title="投球解析システム", initial_sidebar_state="collapsed")

# 左メニューを開くボタンを三本線(☰)にする & 全体デザイン
st.markdown("""
<style>
[data-testid="stExpandSidebarButton"] > *,
[data-testid="stSidebarCollapsedControl"] button > *,
[data-testid="collapsedControl"] button > * { display: none !important; }
[data-testid="stExpandSidebarButton"]::after,
[data-testid="stSidebarCollapsedControl"] button::after,
[data-testid="collapsedControl"] button::after { content: "☰"; font-size: 26px; line-height: 1; }
.stPlotlyChart { border-radius: 16px; overflow: hidden; }
.page-banner { background: linear-gradient(120deg, #0b1f3a 0%, #14457a 60%, #c8102e 140%);
  color: #fff; padding: 18px 24px; border-radius: 14px; margin-bottom: 16px;
  font-size: 26px; font-weight: 800; letter-spacing: .04em; }
.kpi { border-radius: 14px; padding: 16px 18px; color: #fff; box-shadow: 0 4px 14px rgba(0,0,0,.12); }
.kpi .label { font-size: 13px; opacity: .85; }
.kpi .value { font-size: 32px; font-weight: 800; line-height: 1.3; }
.kpi .unit { font-size: 14px; margin-left: 4px; opacity: .85; }
.tbl-wrap { overflow-x: auto; border-radius: 14px; box-shadow: 0 4px 18px rgba(11,31,58,.15); margin-bottom: 8px; }
table.stat { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; background: #fff; color: #14213d; }
table.stat th { background: #0b1f3a; color: #fff; padding: 10px 5px; font-size: 11px; text-align: center; border: none; }
table.stat td { padding: 9px 5px; text-align: center; border: none; border-bottom: 1px solid #e8ecf3; white-space: nowrap; font-size: 13px; }
table.stat tr:nth-child(even) td { background: #f6f8fc; }
table.stat tr:hover td { background: #eaf1ff; }
.badge { display: inline-block; min-width: 72px; padding: 4px 8px; border-radius: 999px; font-weight: 700; font-size: 13px; }
.bar { height: 5px; border-radius: 3px; margin-top: 4px; background: #e3e8f0; min-width: 40px; }
.bar > i { display: block; height: 100%; border-radius: 3px; }
</style>
""", unsafe_allow_html=True)

# ==========================================
# 🔒 簡易パスワード認証システム
# ==========================================
def check_password():
    """パスワードが正しいかチェックし、セッション状態を更新する"""
    if "authenticated" not in st.session_state:
        st.session_state["authenticated"] = False
        st.session_state["is_admin"] = False
    
    if st.session_state["authenticated"]:
        return True

    st.title("🔒 投球解析システム - ログイン")
    
    with st.form("login_form"):
        password_input = st.text_input("パスワードを入力してください", type="password")
        submit_button = st.form_submit_button("ログイン")
        
        if submit_button:
            user_pw = str(st.secrets.get("USER_PASSWORD", "1189"))
            admin_pw = str(st.secrets.get("ADMIN_PASSWORD", "11895589"))
            entered = unicodedata.normalize('NFKC', password_input).strip()
            # 1189の後ろの数字は背番号(例: 118912 → #12)
            number = entered[len(user_pw):] if entered.startswith(user_pw) else ""
            if entered == admin_pw or entered == user_pw or number.isdigit():
                st.session_state.clear()
                st.session_state["authenticated"] = True
                st.session_state["is_admin"] = (entered == admin_pw)
                st.session_state["my_number"] = "" if entered == admin_pw else number
                st.rerun()
            else:
                st.error("❌ パスワードが間違っています。")
                
    return False

if not check_password():
    st.stop()

# ==========================================
# 🚀 メインロジック
# ==========================================

GITHUB_TOKEN = (
    st.secrets.get("PITCHING_FEEDBACK") or 
    st.secrets.get("GITHUB_TOKEN") or 
    os.environ.get("GITHUB_TOKEN", "")
)

GITHUB_REPO = "sakanatama-hub/Pitching-feedback"  
GITHUB_PITCH_FILE_PATH = "data/pitch_data.xlsx"

PLAYER_HANDS = {
    "#11 大栄 陽斗": "右", "#12 村上 崚久": "右", "#13 細川 拓哉": "右", 
    "#14 ヴァデルナ・フェルガス": "左", "#15 渕上 佳輝": "右", "#16 後藤 凌寿": "右", 
    "#17 加藤 泰靖": "右", "#18 市川 祐": "右", "#19 高尾 響": "右", 
    "#20 嘉陽 宗一郎": "右", "#21 池村 健太郎": "左", "#30 平野 大智": "右"
}

# 表記が違っても必ず同一人物として扱う選手(名前にこの文字が入っていれば、右の名前に統一する)
SAME_PERSON = {
    "村上": "#12 村上 崚久",
    "デルナ": "#14 ヴァデルナ・フェルガス",
    "フェルガス": "#14 ヴァデルナ・フェルガス", "フエルガス": "#14 ヴァデルナ・フェルガス"
}

def compact_name(value):
    """背番号・空白・記号を除いた名前(比較用)"""
    s = unicodedata.normalize('NFKC', str(value))
    return re.sub(r"[\s・･.,#\d]", "", s)

ROSTER_BY_NAME = {compact_name(n): n for n in PLAYER_HANDS}

def unify_name(value):
    """選手名の表記ゆれを PLAYER_HANDS の名前に統一する"""
    if pd.isna(value):
        return value
    key = compact_name(value)
    for word, name in SAME_PERSON.items():
        if word in key:
            return name
    return ROSTER_BY_NAME.get(key, " ".join(str(value).split()))

def unify_name_columns(df, columns):
    for c in columns:
        if c in df.columns:
            df[c] = df[c].astype(object).map(unify_name)
    return df

# 🖼️ シルエット画像のRaw URL
SILHOUETTE_IMAGE_URL = "https://raw.githubusercontent.com/sakanatama-hub/Pitching-feedback/main/data/assets%3Arelease_silhouette.png"
# 🖼️ エクステンション用横向きイラストのRaw URL
EXTENSION_IMAGE_URL = "https://raw.githubusercontent.com/sakanatama-hub/Pitching-feedback/main/data/%E3%82%A8%E3%82%AF%E3%82%B9%E3%83%86%E3%83%B3%E3%82%B7%E3%83%A7%E3%83%B3.webp"

# 表記ゆれ・スプリット系およびFastball（ストレート）系完全統一用マッピング
REPLACE_PITCH_DICT = {
    'CurveBall': 'Curveball', 'Curve ball': 'Curveball', 
    'Sinker': '2seam', 
    'Spritter': 'Splitter', 'spritter': 'Splitter', 'Split': 'Splitter', 'splitter': 'Splitter', 'スプリット': 'Splitter',
    'Straight': 'Fastball', 'straight': 'Fastball', 'FB': 'Fastball', 'fb': 'Fastball', 'ストレート': 'Fastball', '四縫線': 'Fastball', '4-Seam': 'Fastball', 'Four-Seam': 'Fastball'
}

ZONE_LABELS_5 = [
    "高め(ボール球)",
    "高め(ストライクゾーン)",
    "真ん中",
    "低め(ストライクゾーン)",
    "低め(ボール球)"
]

def standardize_pitch_types(df):
    """データフレーム内の球種表記を完全統一する関数"""
    if df.empty:
        return df
    
    for col in ['Pitch Type', 'TaggedPitchType']:
        if col in df.columns:
            df[col] = df[col].replace(REPLACE_PITCH_DICT)
            mask_split = df[col].astype(str).str.lower().isin(['spritter', 'split', 'スプリット'])
            df.loc[mask_split, col] = 'Splitter'
            
            mask_fastball = df[col].astype(str).str.lower().isin(['fb', 'straight', 'fastball', 'ストレート', '四縫線', '4-seam', 'four-seam'])
            df.loc[mask_fastball, col] = 'Fastball'
    return df

def normalize_batter_side(val):
    """打者左右（対右打者・対左打者）を正規化する関数"""
    if pd.isna(val):
        return "未記録"
    s = str(val).strip().lower()
    if s in ["r", "right", "右", "対右", "対右打者", "rhb", "rhh"]:
        return "対右打者"
    if s in ["l", "left", "左", "対左", "対左打者", "lhb", "lhh"]:
        return "対左打者"
    if "右" in s or s.startswith("r"):
        return "対右打者"
    if "左" in s or s.startswith("l"):
        return "対左打者"
    return "未記録"

def ensure_batter_side_column(df):
    """データフレームに正規化された BatterSide 列を付与する関数"""
    if df.empty:
        return df
    if 'BatterSide' not in df.columns:
        df['BatterSide'] = "未記録"
    else:
        df['BatterSide'] = df['BatterSide'].apply(normalize_batter_side)
    return df

def assign_5_pitch_height_zones(df, vra_col='VertRelAngle'):
    """
    投球高さを以下の5区分に分類する関数:
    - 高め(ボール球)
    - 高め(ストライクゾーン)
    - 真ん中
    - 低め(ストライクゾーン)
    - 低め(ボール球)
    """
    if df.empty or vra_col not in df.columns:
        return pd.DataFrame(), "データなし"

    work = df.dropna(subset=[vra_col]).copy()
    if work.empty:
        return pd.DataFrame(), "データなし"

    plate_candidates = [
        'PlateLocHeight', 'PlateHeight', 'Height (plate)', 'Plate Height',
        'StrikeZoneHeight', 'z_plate', 'PlateZ', '高さ'
    ]
    found_plate_col = next((c for c in plate_candidates if c in work.columns), None)

    if found_plate_col is not None:
        plate_vals = pd.to_numeric(work[found_plate_col], errors='coerce')
        work['_plate_h'] = plate_vals
        valid_plate = work.dropna(subset=['_plate_h']).copy()
        if not valid_plate.empty:
            med_val = valid_plate['_plate_h'].median()
            # 単位自動判別（m / ft / cm）
            if med_val <= 4.0:
                z_bot, z_top = 0.45, 1.05
            elif med_val <= 15.0:
                z_bot, z_top = 1.50, 3.50
            else:
                z_bot, z_top = 45.0, 105.0

            z_span = z_top - z_bot
            low_mid_cut = z_bot + z_span / 3.0
            mid_high_cut = z_bot + (z_span * 2.0) / 3.0

            def map_plate_zone(h):
                if h > z_top:
                    return "高め(ボール球)"
                elif h > mid_high_cut:
                    return "高め(ストライクゾーン)"
                elif h >= low_mid_cut:
                    return "真ん中"
                elif h >= z_bot:
                    return "低め(ストライクゾーン)"
                else:
                    return "低め(ボール球)"

            valid_plate['HeightZone'] = valid_plate['_plate_h'].apply(map_plate_zone)
            return valid_plate, f"ホームベース高さ ({found_plate_col}) 基準"

    # フォールバック：縦リリース角度（VertRelAngle）の五分位数（20%刻み）で5段階分類
    q80 = work[vra_col].quantile(0.80)
    q60 = work[vra_col].quantile(0.60)
    q40 = work[vra_col].quantile(0.40)
    q20 = work[vra_col].quantile(0.20)

    def map_vra_zone(v):
        if v > q80:
            return "高め(ボール球)"
        elif v > q60:
            return "高め(ストライクゾーン)"
        elif v >= q40:
            return "真ん中"
        elif v >= q20:
            return "低め(ストライクゾーン)"
        else:
            return "低め(ボール球)"

    work['HeightZone'] = work[vra_col].apply(map_vra_zone)
    return work, "縦リリース角度 (VertRelAngle) 5分位基準"

def load_data_from_github(file_path):
    if not GITHUB_TOKEN:
        st.error("【設定エラー】StreamlitのSecretsにトークンが設定されていないか、読み込めていません。")
        return pd.DataFrame()
        
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{file_path}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}"}
    res = requests.get(url, headers=headers)
    
    if res.status_code == 200:
        content = res.json()
        download_url = content["download_url"]
        file_res = requests.get(download_url)
        df = pd.read_excel(io.BytesIO(file_res.content))
        
        df = standardize_pitch_types(df)
        return unify_name_columns(df, ['Player Name'])
    else:
        return pd.DataFrame()

def save_to_github_direct(df_to_save, file_path, message_text="Update pitch data"):
    if not GITHUB_TOKEN:
        return False, "Secretsにトークンが設定されていません。"
        
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{file_path}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}"}
    
    res = requests.get(url, headers=headers)
    sha = None
    if res.status_code == 200:
        file_info = res.json()
        sha = file_info.get("sha")

    df_to_save = standardize_pitch_types(df_to_save)

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
        df_to_save.to_excel(writer, index=False)
    excel_data = output.getvalue()
    
    content_b64 = base64.b64encode(excel_data).decode("utf-8")
    
    payload = {
        "message": message_text,
        "content": content_b64
    }
    if sha:
        payload["sha"] = sha
        
    put_res = requests.put(url, headers=headers, json=payload)
    
    if put_res.status_code in [200, 201]:
        st.session_state['pitch_df'] = df_to_save
        return True, "成功"
    else:
        return False, put_res.json().get("message", "GitHubへの保存に失敗しました。")

if 'pitch_df' not in st.session_state:
    with st.spinner("GitHubから最新の投球データを読み込み中..."):
        st.session_state['pitch_df'] = load_data_from_github(GITHUB_PITCH_FILE_PATH)

if 'is_uploading' not in st.session_state:
    st.session_state['is_uploading'] = False

# 画面に表示しない選手(データはGitHubに残ります。戻すときはここから名前を消す)
HIDDEN_PLAYERS = ["大栄"]
VISIBLE_PLAYERS = [n for n in PLAYER_HANDS if not any(h in n for h in HIDDEN_PLAYERS)]

def is_hidden(name):
    return any(h in str(name) for h in HIDDEN_PLAYERS)

def visible_df():
    """表示用のデータ(非表示の選手を除く)"""
    df = st.session_state['pitch_df']
    if 'Player Name' in df.columns:
        df = df[~df['Player Name'].apply(is_hidden).astype(bool)]
    return df.copy()

# --- 🎨 視認性重視・高コントラスト球種カラーマップ ---
COLOR_MAP_PITCH = {
    "Fastball": "#E60000", "Straight": "#E60000", "ストレート": "#E60000", "四縫線": "#E60000", "4-Seam": "#E60000", "Four-Seam": "#E60000",
    "Curve": "#000080", "Curveball": "#000080", "CurveBall": "#000080", "CU": "#000080", "カーブ": "#000080",
    "Slider": "#FFD700", "SL": "#FFD700", "スライダー": "#FFD700", "Sweeper": "#8A2BE2", "スイーパー": "#8A2BE2",
    "Cutter": "#FF4500", "Cut": "#FF4500", "カット": "#FF4500", "カットボール": "#FF4500",
    "Split": "#0066FF", "Splitter": "#0066FF", "Spritter": "#0066FF", "スプリット": "#0066FF", "フォーク": "#0066FF", "FS": "#0066FF",
    "Changeup": "#00A86B", "ChangeUp": "#00A86B", "CH": "#00A86B", "チェンジアップ": "#00A86B",
    "Sinker": "#FF1493", "2seam": "#FF1493", "TwoSeam": "#FF1493", "Two-Seam": "#FF1493", "Two seam": "#FF1493", "ツーシーム": "#FF1493"
}

PITCH_ORDER_RANK = {
    "fastball": 1, "straight": 1, "ストレート": 1, "四縫線": 1, "4-seam": 1, "four-seam": 1,
    "curve": 2, "curveball": 2, "cu": 2, "カーブ": 2,
    "slider": 3, "sl": 3, "スライダー": 3, "sweeper": 3, "スイーパー": 3,
    "cutter": 4, "cut": 4, "カット": 4, "カットボール": 4,
    "split": 5, "splitter": 5, "spritter": 5, "スプリット": 5, "フォーク": 5, "fs": 5,
    "changeup": 6, "ch": 6, "チェンジアップ": 6,
    "sinker": 7, "2seam": 7, "si": 7, "シンカー": 7, "twoseam": 7, "two-seam": 7, "two seam": 7, "ツーシーム": 7
}

def get_pitch_rank(pitch_type_str):
    if not pitch_type_str or pd.isna(pitch_type_str):
        return 99
    pt_norm = str(pitch_type_str).strip().lower()
    return PITCH_ORDER_RANK.get(pt_norm, 98)

def sort_pitch_types(pitch_types_list):
    return sorted(list(set(pitch_types_list)), key=lambda x: (get_pitch_rank(x), str(x)))

def get_pitch_color(pitch_type_str):
    if not pitch_type_str or pd.isna(pitch_type_str):
        return "#808080"
    pt = str(pitch_type_str).strip()
    if pt in COLOR_MAP_PITCH:
        return COLOR_MAP_PITCH[pt]
    for k, v in COLOR_MAP_PITCH.items():
        if k.lower() == pt.lower():
            return v
    return "#808080"

def add_symbol_column(df, is_right_hand=True):
    """球種に応じたプロット形状（Symbol）をデータフレームに追加する関数"""
    if df.empty or 'Pitch Type' not in df.columns:
        if 'Symbol' not in df.columns:
            df['Symbol'] = 'circle'
        return df
    
    symbols = []
    cut_sym = 'triangle-left' if is_right_hand else 'triangle-right'
    
    for pt in df['Pitch Type']:
        if pd.isna(pt):
            symbols.append('circle')
            continue
        pt_lower = str(pt).strip().lower()
        if any(k in pt_lower for k in ["fastball", "straight", "ストレート", "四縫線", "4-seam", "four-seam", "fb"]):
            symbols.append('circle')
        elif any(k in pt_lower for k in ["sinker", "2seam", "twoseam", "two-seam", "two seam", "ツーシーム"]):
            symbols.append('star')
        elif any(k in pt_lower for k in ["slider", "sl", "スライダー", "sweeper", "スイーパー"]):
            symbols.append('diamond')
        elif any(k in pt_lower for k in ["cutter", "cut", "カット"]):
            symbols.append(cut_sym)
        elif any(k in pt_lower for k in ["curve", "cu", "カーブ"]):
            symbols.append('triangle-up')
        elif any(k in pt_lower for k in ["changeup", "ch", "チェンジアップ"]):
            symbols.append('square')
        elif any(k in pt_lower for k in ["split", "splitter", "spritter", "フォーク", "fs"]):
            symbols.append('triangle-down')
        else:
            symbols.append('circle')
            
    df['Symbol'] = symbols
    return df

COLUMN_MAP = {
    'TaggedPitchType': 'Pitch Type', 'RelSpeed': 'Velocity', 'SpinRate': 'Spin Rate',
    'Tilt': 'Spin Direction', 'InducedVertBreak': 'VB', 'HorzBreak': 'HB',
    'SpinEfficiency': 'Spin Efficiency',
    'Total Spin': 'Spin Rate',
    'True Spin (release)': 'True Spin',
    'Spin Efficiency (release)': 'Spin Efficiency',
    'Spin Direction': 'Spin Direction',
    'VB (trajectory)': 'VB',
    'HB (trajectory)': 'HB',
    'Velocity': 'Velocity',
    'RelHeight': 'RelHeight',
    'RelSide': 'RelSide',
    'Release Height': 'RelHeight',
    'Release Side': 'RelSide',
    'Release Height (release)': 'RelHeight',
    'Release Side (release)': 'RelSide',
    'Release Extension': 'Extension',
    'ReleaseExtension': 'Extension',
    'Extension (release)': 'Extension',
    'Extension [m]': 'Extension',
    'VertRelAngle': 'VertRelAngle',
    'VerticalReleaseAngle': 'VertRelAngle',
    'Vertical Release Angle': 'VertRelAngle',
    'BatterSide': 'BatterSide',
    'Batter Side': 'BatterSide',
    'Bats': 'BatterSide',
    'HitSide': 'BatterSide',
    'BatterStand': 'BatterSide',
    '打席': 'BatterSide'
}

def time_to_degrees(time_str):
    try:
        match = re.match(r"(\d+):(\d+)", str(time_str))
        if not match: return 0.0
        hh, mm = map(int, match.groups())
        return ((hh % 12) * 60 + mm) * 0.5
    except:
        return 0.0

def extract_date_from_filename(filename):
    match_yy = re.search(r'(\d{2})[./-](\d{1,2})[./-](\d{1,2})', filename)
    if match_yy:
        yy, m, d = match_yy.groups()
        try:
            return date(2000 + int(yy), int(m), int(d)).strftime('%Y-%m-%d')
        except:
            pass

    match_hyphen = re.search(r'(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?', filename)
    if match_hyphen:
        y, m, d = match_hyphen.groups()
        try:
            return date(int(y), int(m), int(d)).strftime('%Y-%m-%d')
        except:
            pass
            
    match_8 = re.search(r'(\d{4})(\d{2})(\d{2})', filename)
    if match_8:
        y, m, d = match_8.groups()
        try:
            return date(int(y), int(m), int(d)).strftime('%Y-%m-%d')
        except:
            pass
            
    return date.today().strftime('%Y-%m-%d')

@st.cache_data(ttl=3600)
def get_processed_silhouette_b64(is_right_handed=True):
    headers = {}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"token {GITHUB_TOKEN}"

    try:
        r = requests.get(SILHOUETTE_IMAGE_URL, headers=headers, timeout=5)
        if r.status_code != 200:
            return None

        img = Image.open(io.BytesIO(r.content)).convert("RGBA")
        datas = img.getdata()
        newData = []
        for item in datas:
            if item[0] > 210 and item[1] > 210 and item[2] > 210:
                newData.append((255, 255, 255, 0))
            else:
                newData.append(item)
        img.putdata(newData)
        
        if is_right_handed:
            img = ImageOps.mirror(img)
            
        buffered = io.BytesIO()
        img.save(buffered, format="PNG")
        return f"data:image/png;base64,{base64.b64encode(buffered.getvalue()).decode('utf-8')}"
    except Exception as e:
        return None

@st.cache_data(ttl=3600)
def get_processed_extension_silhouette_b64():
    headers = {}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"token {GITHUB_TOKEN}"

    try:
        r = requests.get(EXTENSION_IMAGE_URL, headers=headers, timeout=5)
        if r.status_code != 200:
            return None

        img = Image.open(io.BytesIO(r.content)).convert("RGBA")
        datas = img.getdata()
        newData = []
        for item in datas:
            if max(item[:3]) > 100:
                newData.append((255, 255, 255, 0))
            else:
                newData.append(item)
        img.putdata(newData)
            
        buffered = io.BytesIO()
        img.save(buffered, format="PNG")
        return f"data:image/png;base64,{base64.b64encode(buffered.getvalue()).decode('utf-8')}"
    except Exception as e:
        return None

def add_pitcher_url_background(fig, is_right_handed=True):
    img_src = get_processed_silhouette_b64(is_right_handed)
    if img_src:
        x_min, x_max = (-0.42, 0.98) if is_right_handed else (-0.98, 0.42)
        y_min, y_max = -0.88, 1.72
        fig.add_layout_image(dict(source=img_src, xref="x", yref="y", x=x_min, y=y_max, sizex=abs(x_max - x_min), sizey=abs(y_max - y_min), sizing="stretch", opacity=0.45, layer="below"))

def add_extension_url_background(fig):
    img_src = get_processed_extension_silhouette_b64()
    if img_src:
        fig.add_layout_image(dict(source=img_src, xref="x", yref="y", x=-0.12, y=2.05, sizex=2.15, sizey=2.05, xanchor="left", yanchor="top", sizing="stretch", opacity=0.40, layer="below"))

# ==========================================
# 🎨 グラフ・表デザイン用ヘルパー
# ==========================================
def get_pitch_symbol(pt, is_right_hand=True):
    """全グラフで同じ球種は同じ形になるようにする"""
    return add_symbol_column(pd.DataFrame({'Pitch Type': [pt]}), is_right_hand)['Symbol'].iloc[0]

def hex_to_rgba(hex_color, alpha):
    h = hex_color.lstrip('#')
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha})"

def add_glow_points(fig, x, y, symbol, color, name, size=10, hovertext=None, showlegend=True, text=None):
    """光彩付きのマーカー(形はそのまま)"""
    fig.add_trace(go.Scatter(
        x=x, y=y, mode='markers', legendgroup=name, showlegend=False, hoverinfo='skip',
        marker=dict(size=size * 2, symbol=symbol, color=color, opacity=0.18)
    ))
    fig.add_trace(go.Scatter(
        x=x, y=y, mode='markers+text' if text is not None else 'markers',
        name=name, legendgroup=name, showlegend=showlegend,
        text=text, textposition='top center', textfont=dict(size=12, color='#14213d'),
        hovertext=hovertext, hoverinfo='text' if hovertext is not None else 'x+y+name',
        marker=dict(size=size, symbol=symbol, color=color, line=dict(width=1.2, color='#14213d'))
    ))

def add_average_points(fig, means, cx, cy, pts, is_right_hand):
    """球種別平均と、それらを結んだうっすらした範囲"""
    ring = convex_hull(means[[cx, cy]].values)
    ring = ring + ring[:1]
    fig.add_trace(go.Scatter(x=[p[0] for p in ring], y=[p[1] for p in ring], mode='lines', fill='toself',
                             fillcolor='rgba(20,33,61,.08)', line=dict(color='rgba(20,33,61,.35)', width=2),
                             showlegend=False, hoverinfo='skip', meta={'role': 'hull'}))
    for pt in pts:
        mx, my = float(means.loc[pt, cx]), float(means.loc[pt, cy])
        before = len(fig.data)
        add_glow_points(fig, [mx], [my], get_pitch_symbol(pt, is_right_hand), get_pitch_color(pt), pt, size=18, text=[str(pt)],
                        hovertext=[f"{pt}<br>HB {mx:.1f}cm / VB {my:.1f}cm"])
        fig.data[before].meta = {'keys': [f"p:{pt}"]}
        fig.data[before + 1].meta = {'toggle': f"p:{pt}", 'keys': [f"p:{pt}"], 'anchor': True}

def add_movement_backdrop(fig):
    """変化量マップの背景(4象限の色分け + 同心円)"""
    quads = [(0, 0, 70, 70, "#ffe3e3"), (-70, 0, 0, 70, "#e3efff"),
             (-70, -70, 0, 0, "#e6f8ea"), (0, -70, 70, 0, "#fff4d6")]
    for x0, y0, x1, y1, col in quads:
        fig.add_shape(type="rect", x0=x0, y0=y0, x1=x1, y1=y1, fillcolor=col, opacity=0.65, line_width=0, layer="below")
    for r in (15, 30, 45, 60):
        fig.add_shape(type="circle", x0=-r, y0=-r, x1=r, y1=r, line=dict(color="rgba(20,33,61,.22)", width=1, dash="dot"), layer="below")
        fig.add_annotation(x=0, y=r - 2.5, text=f"{r}", showarrow=False, font=dict(size=10, color="rgba(20,33,61,.5)"))
    fig.add_hline(y=0, line_width=1.5, line_color="#14213d")
    fig.add_vline(x=0, line_width=1.5, line_color="#14213d")

def style_movement_fig(fig):
    fig.update_layout(
        height=520, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor='white',
        legend=dict(orientation='h', yanchor='top', y=-0.14, xanchor='center', x=0.5, title_text=''),
        xaxis=dict(range=[-70, 70], dtick=20, showgrid=False, zeroline=False, constrain='domain', title='横変化量 HB [cm]'),
        yaxis=dict(range=[-70, 70], dtick=20, showgrid=False, zeroline=False, scaleanchor="x", scaleratio=1, constrain='domain', title='縦変化量 VB [cm]')
    )

def add_sky_backdrop(fig):
    """図全体を同じ青にして、白い部分が出ないようにする"""
    fig.update_layout(paper_bgcolor=SKY_COLOR, plot_bgcolor=SKY_COLOR)

def style_release_fig(fig, x_range, y_range):
    fig.update_layout(
        height=500, margin=dict(l=10, r=10, t=10, b=10),
        legend=dict(orientation='h', yanchor='top', y=-0.14, xanchor='center', x=0.5, title_text=''),
        xaxis=dict(range=x_range, dtick=0.2, gridcolor='rgba(255,255,255,.9)', zeroline=False, constrain='domain', title='左右 [m]'),
        yaxis=dict(range=y_range, dtick=0.2, gridcolor='rgba(255,255,255,.9)', zeroline=False, scaleanchor="x", scaleratio=1, constrain='domain', title='高さ [m]')
    )
    fig.add_vline(x=0, line_dash="dash", line_color="gray")

def add_team_star(fig, x, y):
    if x is None or y is None:
        return
    fig.add_trace(go.Scatter(
        x=[x], y=[y], mode='markers', name='チーム平均', legendgroup='チーム平均',
        marker=dict(size=20, color='black', symbol='star', line=dict(width=1.5, color='white')),
        hoverinfo='text', hovertext=f"チーム平均<br>高さ: {y:.2f}m<br>左右: {x:.2f}m"
    ))

def build_extension_fig():
    """投手シルエット付きのエクステンション図の土台"""
    fig = go.Figure()
    add_sky_backdrop(fig)
    fig.add_shape(type="path", path="M -5,0.42 L 0,0.40 L 6,0.10 L 6,-3 L -5,-3 Z", fillcolor="#d9c7a3", line_width=0, layer="below")
    fig.add_shape(type="rect", x0=-5, x1=6, y0=-3, y1=0, fillcolor="#b5835a", line_width=0, layer="below")
    add_extension_url_background(fig)
    for d in (0.5, 1.0, 1.5, 2.0):
        fig.add_shape(type="line", x0=d, x1=d, y0=0, y1=2.3, line=dict(color="rgba(20,33,61,.18)", width=1, dash="dot"), layer="below")
    fig.add_vline(x=0, line_width=3, line_color="#14213d")
    fig.add_annotation(x=0, y=-0.06, text="⌂ プレート", showarrow=False, xanchor="left", font=dict(size=11, color="white"))
    fig.update_layout(
        height=460, margin=dict(l=10, r=10, t=10, b=10),
        legend=dict(orientation='h', yanchor='top', y=-0.16, xanchor='center', x=0.5, title_text=''),
        xaxis=dict(range=[-0.1, 2.5], dtick=0.5, showgrid=False, zeroline=False, title='エクステンション [m]'),
        yaxis=dict(range=[-0.12, 2.3], dtick=0.5, showgrid=False, zeroline=False, title='高さ [m]')
    )
    return fig

def render_summary_table(stats_df):
    """平均データサマリーをデザインされた表で表示する"""
    decimals = {"平均球速": 1, "最高球速": 1, "平均回転数": 0, "回転効率 (%)": 1,
                "縦変化量 (VB)": 1, "横変化量 (HB)": 1, "ストレート比 (%)": 1}
    head = "".join(f"<th>{html.escape('球種' if c == 'Pitch Type' else str(c))}</th>" for c in stats_df.columns)
    maxima = {c: stats_df[c].max() for c in ("平均球速", "最高球速", "平均回転数") if c in stats_df.columns}
    body = ""
    for _, row in stats_df.iterrows():
        color = get_pitch_color(row['Pitch Type'])
        text_color = "#14213d" if color.upper() == "#FFD700" else "#fff"
        cells = ""
        for col in stats_df.columns:
            val = row[col]
            if col == 'Pitch Type':
                cells += f'<td><span class="badge" style="background:{color};color:{text_color}">{html.escape(str(val))}</span></td>'
                continue
            if pd.isna(val):
                cells += "<td>–</td>"
                continue
            shown = f"{val:.{decimals.get(col, 2)}f}"
            if col in maxima and pd.notna(maxima[col]) and maxima[col] > 0:
                width = max(0, min(100, val / maxima[col] * 100))
                cells += f'<td><b>{shown}</b><div class="bar"><i style="width:{width:.0f}%;background:{color}"></i></div></td>'
            else:
                cells += f"<td>{shown}</td>"
        body += f"<tr>{cells}</tr>"
    st.markdown(f'<div class="tbl-wrap"><table class="stat"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>', unsafe_allow_html=True)

SKY_COLOR = "#dcebfb"

def show_chart(fig, key=None, linked=False):
    """色を固定して表示する(ダークテーマでも白文字・白はみ出しが起きないようにする)"""
    paper = fig.layout.paper_bgcolor or 'white'
    plot = fig.layout.plot_bgcolor or 'white'
    text_color = fig.layout.font.color or '#14213d'
    fig.update_layout(template='plotly_white')
    fig.update_layout(paper_bgcolor=paper, plot_bgcolor=plot, font=dict(color=text_color),
                      legend=dict(traceorder='normal', font=dict(color=text_color)))
    if linked:
        page = fig.to_html(full_html=False, include_plotlyjs='cdn', post_script=LINKED_LEGEND_JS,
                           config={'responsive': True, 'displaylogo': False})
        st.components.v1.html('<style>body{margin:0}</style>' + page, height=int(fig.layout.height or 450) + 8)
    else:
        st.plotly_chart(fig, use_container_width=True, key=key, theme=None)

# 凡例クリックで「月」「球種」を切り替え、線で結んだ図形も描き直す
LINKED_LEGEND_JS = """
var gd = document.getElementById('{plot_id}'); var off = {};
function hull(p){
  if(p.length < 3) return p;
  p = p.slice().sort(function(a,b){ return a[0]-b[0] || a[1]-b[1]; });
  function cr(o,a,b){ return (a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0]); }
  function half(pts){ var h=[]; pts.forEach(function(q){ while(h.length>1 && cr(h[h.length-2],h[h.length-1],q)<=0) h.pop(); h.push(q); }); h.pop(); return h; }
  var r = half(p).concat(half(p.slice().reverse())); r.push(r[0]); return r;
}
function apply(){
  var anchors = [];
  gd.data.forEach(function(t,i){
    var m = t.meta; if(!m || m.role) return;
    var v = true;
    if(m.toggle && off[m.toggle]) v = 'legendonly';
    else if(m.keys && m.keys.some(function(k){ return off[k]; })) v = false;
    Plotly.restyle(gd, {visible: v}, [i]);
    if(m.anchor && v === true) anchors.push([t.x[0], t.y[0]]);
  });
  gd.data.forEach(function(t,i){
    var m = t.meta; if(!m || !m.role) return;
    var p = m.role === 'hull' ? hull(anchors) : anchors;
    Plotly.restyle(gd, {x: [p.map(function(a){return a[0];})], y: [p.map(function(a){return a[1];})]}, [i]);
  });
}
gd.on('plotly_legendclick', function(e){
  var m = gd.data[e.curveNumber].meta;
  if(!m || !m.toggle) return true;
  off[m.toggle] = !off[m.toggle]; apply(); return false;
});
gd.on('plotly_legenddoubleclick', function(){ return false; });
"""

def convex_hull(points):
    """点を囲む外周(反時計回り)"""
    pts = sorted(set((float(x), float(y)) for x, y in points))
    if len(pts) < 3:
        return pts
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    def half(seq):
        h = []
        for q in seq:
            while len(h) > 1 and cross(h[-2], h[-1], q) <= 0:
                h.pop()
            h.append(q)
        return h[:-1]
    return half(pts) + half(pts[::-1])

def polygon_area(points):
    n = len(points)
    if n < 3:
        return 0.0
    return abs(sum(points[i][0] * points[(i + 1) % n][1] - points[(i + 1) % n][0] * points[i][1] for i in range(n))) / 2

def add_ellipse(fig, cx, cy, rx, ry, color, group, alpha=0.2):
    """凡例で一緒に消せる楕円"""
    t = np.linspace(0, 2 * np.pi, 60)
    fig.add_trace(go.Scatter(x=cx + rx * np.cos(t), y=cy + ry * np.sin(t), mode='lines', fill='toself',
                             fillcolor=hex_to_rgba(color, alpha), line=dict(color=color, width=1.5),
                             legendgroup=group, showlegend=False, hoverinfo='skip'))

# ==========================================
# 🧑 選手写真・データ共通処理
# ==========================================
def player_number(name):
    m = re.match(r"#(\d+)", str(name))
    return m.group(1) if m else ""

@st.cache_data(ttl=600, show_spinner=False)
def get_player_photo_b64(name):
    """data/「背番号 名字.png」を読み込み、軽くして返す"""
    number = player_number(name)
    if not number:
        return None
    surname = str(name).split()[1].split("・")[0]
    headers = {"Authorization": f"token {GITHUB_TOKEN}"} if GITHUB_TOKEN else {}
    # Macからアップロードしたファイル名は濁点が分かれている(NFD)ことがあるので両方試す
    for form in ("NFC", "NFD"):
        filename = urllib.parse.quote(unicodedata.normalize(form, f"{number} {surname}.png"))
        try:
            r = requests.get(f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/data/{filename}", headers=headers, timeout=10)
            if r.status_code != 200:
                continue
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            img.thumbnail((800, 800))
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=85)
            return base64.b64encode(out.getvalue()).decode("utf-8")
        except Exception:
            continue
    return None

def show_photo(name, height=360):
    """写真の縦横比に関係なく、必ず同じ高さの枠で表示する(写真は切り取らない)"""
    data = get_player_photo_b64(name)
    if data:
        inner = f'<img src="data:image/jpeg;base64,{data}" style="width:100%;height:100%;object-fit:contain;display:block">'
    else:
        inner = f'<div style="color:#cfd8e6;font-size:13px;padding:12px;text-align:center">📷<br>{html.escape(str(name))}<br>写真が見つかりません</div>'
    st.markdown(f'<div style="background:#0d0d0d;border-radius:14px;overflow:hidden;height:{height}px;display:flex;align-items:center;justify-content:center">{inner}</div>', unsafe_allow_html=True)

def prepare_data(df):
    """数値変換・球種の統一などをまとめて行う"""
    df = standardize_pitch_types(df.copy()).dropna(subset=['Player Name'])
    kato = df['Player Name'].astype(str).str.contains("加藤") & df['Pitch Type'].astype(str).isin(['Slider', 'slider', 'SL', 'sl', 'スライダー'])
    df.loc[kato, 'Pitch Type'] = 'Sweeper'
    for c in ['Velocity', 'Spin Rate', 'Spin Efficiency', 'VB', 'HB', 'RelHeight', 'RelSide', 'Extension', 'VertRelAngle']:
        df[c] = pd.to_numeric(df[c].astype(str).str.replace('%', ''), errors='coerce') if c in df.columns else np.nan
    for c in ['Spin Direction', 'Data Type', 'Date']:
        if c not in df.columns:
            df[c] = np.nan
    if 'Data Source' not in df.columns:
        df['Data Source'] = "Trackman（トラックマン）"
    df['Data Source'] = df['Data Source'].fillna("Trackman（トラックマン）")
    return df

def trackman_only(df):
    return df[df['Data Source'].astype(str).str.contains("Trackman")].copy()

def spin_source(df):
    """回転データはRapsodo優先、なければTrackman"""
    rap = df[df['Data Source'].astype(str).str.contains("Rapsodo")]
    return rap.copy() if not rap.empty else trackman_only(df)

def detect_device(filename):
    """ファイル名から計測機器を判別する"""
    s = unicodedata.normalize('NFKC', filename).lower()
    is_track = "トラックマン" in s or "trackman" in s
    is_rap = "ラプソード" in s or "rapsodo" in s
    if is_track == is_rap:
        return None
    return "Trackman（トラックマン）" if is_track else "Rapsodo（ラプソード）"

# ==========================================
# 🕸️ 6項目の能力図
# ==========================================
def score(value, zero_at, ten_at):
    if value is None or pd.isna(value):
        return None
    return float(np.clip((value - zero_at) / (ten_at - zero_at) * 10, 0, 10))

def ability_values(df_all_src, df_track, df_spin):
    """df_all_src=球速用 / df_track=位置・変化量用 / df_spin=回転用"""
    fb = df_track[df_track['Pitch Type'] == 'Fastball']
    velo = df_all_src.loc[df_all_src['Pitch Type'] == 'Fastball', 'Velocity'].mean()

    def daily_spread(col):
        values = fb.dropna(subset=[col]).groupby('Date')[col]
        spread = (values.max() - values.min())[values.count() >= 2] * 100
        return float(spread.mean()) if not spread.empty else np.nan

    means = df_track.dropna(subset=['Pitch Type', 'HB', 'VB']).groupby('Pitch Type')[['HB', 'VB']].mean()
    area = polygon_area(convex_hull(means.values)) if len(means) >= 3 else np.nan
    eff = df_spin.loc[df_spin['Pitch Type'] == 'Fastball', 'Spin Efficiency'].mean()
    vra = df_track.dropna(subset=['Pitch Type', 'VertRelAngle']).groupby('Pitch Type')['VertRelAngle'].mean()
    others = vra.drop('Fastball', errors='ignore')
    diff = float((others - vra['Fastball']).abs().mean()) if 'Fastball' in vra.index and not others.empty else np.nan

    w, h = daily_spread('RelSide'), daily_spread('RelHeight')
    return [("ストレート球速", velo, "{:.1f}km/h", score(velo, 130, 155)),
            ("リリース安定(左右)", w, "{:.1f}cm", score(w, 20, 5)),
            ("リリース安定(上下)", h, "{:.1f}cm", score(h, 22.5, 7.6)),
            ("球種幅", area, "{:.0f}cm²", score(area, 500, 2000)),
            ("ストレート回転効率", eff, "{:.1f}%", score(eff, 70, 100)),
            ("リリース角度の近さ", diff, "差{:.2f}°", score(diff, 4, 0.5))]

def split_sources(df, source_filter="両方"):
    """(全体, 位置・変化量用, 回転用) に分ける。機器を1つ選んだら全部その機器のデータ"""
    if source_filter.startswith(("Trackman", "Rapsodo")):
        key = "Trackman" if source_filter.startswith("Trackman") else "Rapsodo"
        own = df[df['Data Source'].astype(str).str.contains(key)].copy()
        return own, own, own
    spin = pd.concat([spin_source(g) for _, g in df.groupby('Player Name')]) if not df.empty else df.copy()
    return df, trackman_only(df), spin

def team_scores(team_df, source_filter="両方"):
    """各項目の点数をチーム(表示中の投手)で平均する"""
    rows = []
    for _, own in team_df.groupby('Player Name'):
        base, pos, spin = split_sources(own, source_filter)
        rows.append([np.nan if s is None else s for *_, s in ability_values(base, pos, spin)])
    if not rows:
        return None
    table = pd.DataFrame(rows)
    return [None if pd.isna(v) else float(v) for v in table.mean()]

def render_ability_chart(df_all_src, df_track, df_spin, key, team=None, color="#ff3b5c", compact=False, height=None):
    items = ability_values(df_all_src, df_track, df_spin)
    short = {"ストレート球速": "球速", "リリース安定(左右)": "左右安定", "リリース安定(上下)": "上下安定",
             "球種幅": "球種幅", "ストレート回転効率": "回転効率", "リリース角度の近さ": "角度差"}
    if compact:
        labels = [f"{short[n]}<br><b>{'–' if s is None else f'{s:.1f}'}</b>" for n, v, fmt, s in items]
    else:
        labels = [f"{n}<br><b>{'データなし' if s is None else f'{s:.1f}'}</b>" + ("" if s is None else f"  ({fmt.format(v)})")
                  for n, v, fmt, s in items]
    scores = [0 if s is None else s for *_, s in items]
    valid = [s for *_, s in items if s is not None]
    total = f"{sum(valid) / len(valid):.1f}" if valid else "–"

    fig = go.Figure()
    if team:
        values = [0 if v is None else v for v in team]
        fig.add_trace(go.Scatterpolar(r=values + values[:1], theta=labels + labels[:1], name='チーム平均', fill='toself',
                                      fillcolor='rgba(255,255,255,.10)', line=dict(color='rgba(255,255,255,.55)', width=1.5, dash='dash'),
                                      mode='lines', hovertemplate='チーム平均 %{r:.1f}<extra></extra>'))
    fig.add_trace(go.Scatterpolar(r=scores + scores[:1], theta=labels + labels[:1], name='本人', fill='toself',
                                  fillcolor=hex_to_rgba(color, 0.35), line=dict(color=color, width=3),
                                  marker=dict(size=9, color='#ffd166', line=dict(color='white', width=1)),
                                  hovertemplate='本人 %{r:.1f}<extra></extra>'))
    margin = dict(l=48, r=48, t=80, b=78) if compact else dict(l=110, r=110, t=75, b=95)
    fig.update_layout(
        height=height or (400 if compact else 470), margin=margin, paper_bgcolor='#0b1730', font=dict(color='#e8f0ff'),
        title=dict(text=f"<span style='font-size:11px;color:#8fb4ff'>ABILITY CHART</span><br><b>総合 <span style='color:#ffd166'>{total}</span></b>",
                   x=0.04, y=0.96, font=dict(size=20, color='#ffffff')),
        legend=dict(orientation='h', yref='container', yanchor='bottom', y=0.01, xanchor='center', x=0.5),
        polar=dict(bgcolor='#12244a', gridshape='linear',
                   angularaxis=dict(rotation=90, direction='clockwise', tickfont=dict(size=11 if compact else 12, color='#e8f0ff'),
                                    gridcolor='rgba(143,180,255,.25)', linecolor='rgba(143,180,255,.6)'),
                   radialaxis=dict(range=[0, 10], tickvals=[2, 4, 6, 8, 10], showticklabels=False, showline=False,
                                   gridcolor='rgba(143,180,255,.25)')))
    show_chart(fig, key)

# ==========================================
# 🏠 ホーム
# ==========================================
def go_to_analysis(name):
    st.session_state["nav_page"] = "📊 分析フィードバック"
    st.session_state["pitch_view_p"] = name

def my_player():
    number = st.session_state.get("my_number", "")
    return next((n for n in VISIBLE_PLAYERS if player_number(n) == number), None)

def render_featured_player(df):
    """選手を5人ランダムに紹介(ログイン時に背番号を入れた人は必ず先頭)"""
    mine = my_player()
    if "featured_players" not in st.session_state:
        registered = set(df['Player Name'])
        pool = [n for n in VISIBLE_PLAYERS if n != mine]
        random.shuffle(pool)
        pool.sort(key=lambda n: n not in registered)  # データがある選手を優先
        st.session_state["featured_players"] = (([mine] if mine else []) + pool)[:5]
    for col, name in zip(st.columns(5), st.session_state["featured_players"]):
        with col:
            show_photo(name, height=260)
            st.markdown(f'<div style="display:flex;align-items:center;justify-content:center;text-align:center;height:46px;line-height:1.35;font-size:15px;font-weight:800;margin:4px 0">{html.escape(name)}</div>', unsafe_allow_html=True)
            st.button("個人分析へ ▶", key=f"btn_featured_{player_number(name)}", type="primary", use_container_width=True,
                      on_click=go_to_analysis, args=(name,))

def render_rankings(df):
    """各項目のトップ3"""
    track = trackman_only(df)
    spin = pd.concat([spin_source(g) for _, g in df.groupby('Player Name')])

    def top3(data, pitches, col, ascending=False, absolute=False):
        sub = data[data['Pitch Type'].isin(pitches)].dropna(subset=[col])
        if sub.empty:
            return []
        means = sub.groupby(['Player Name', 'Pitch Type'])[col].mean() if ascending else sub.groupby('Player Name')[col].mean()
        if absolute:
            means = means.abs()
        means = means.sort_values(ascending=ascending)
        if ascending:  # 落ちる系は投手ごとに一番落ちる球種を採用
            means = means.reset_index().drop_duplicates('Player Name').set_index(['Player Name', 'Pitch Type'])[col]
        return list(means.head(3).items())

    boards = [("ストレート球速", top3(df, ['Fastball'], 'Velocity'), "km/h"),
              ("ストレート回転効率", top3(spin, ['Fastball'], 'Spin Efficiency'), "%"),
              ("ストレート縦変化量", top3(track, ['Fastball'], 'VB'), "cm"),
              ("スライダー横変化量", top3(track, ['Slider', 'Sweeper'], 'HB', absolute=True), "cm"),
              ("落ちる球の縦変化量", top3(track, ['Splitter', 'フォーク', 'Changeup', 'ChangeUp', 'チェンジアップ', 'CH', 'FS'], 'VB', ascending=True), "cm")]
    st.subheader("🏆 ランキング TOP3")
    for col, (title, rows, unit) in zip(st.columns(5), boards):
        body = ""
        for medal, (key, value) in zip(["🥇", "🥈", "🥉"], rows):
            name, pitch = key if isinstance(key, tuple) else (key, None)
            note = f'<span style="font-size:11px;opacity:.6"> {html.escape(str(pitch))}</span>' if pitch else ""
            body += (f'<div style="padding:8px 0;border-bottom:1px solid #e8ecf3"><div style="font-size:13px">{medal} {html.escape(str(name))}{note}</div>'
                     f'<div style="font-size:22px;font-weight:800;text-align:right">{value:.1f}<span style="font-size:12px"> {unit}</span></div></div>')
        col.markdown(f'<div style="background:#fff;color:#14213d;border-radius:14px;overflow:hidden;box-shadow:0 4px 14px rgba(11,31,58,.15)">'
                     f'<div style="background:#0b1f3a;color:#fff;padding:9px;text-align:center;font-weight:700;font-size:13px">{title}</div>'
                     f'<div style="padding:0 10px 8px">{body or "<div style=padding:12px>データなし</div>"}</div></div>', unsafe_allow_html=True)
    st.caption("投手ごとの平均値。回転効率はストレートの値、スライダーはスイーパーを含み横変化の大きさ順、落ちる球は縦変化量が小さい順。")

def spread_points(points, gap_x, gap_y, rounds=300):
    """重なる丸だけを、読める最小限の距離まで離す"""
    pos = np.array(points, dtype=float) / [gap_x, gap_y]  # 丸の直径=1の座標
    for _ in range(rounds):
        moved = False
        for a in range(len(pos)):
            for b in range(a + 1, len(pos)):
                d = pos[b] - pos[a]
                dist = float(np.hypot(*d))
                if dist < 0.999:
                    unit = d / dist if dist > 1e-6 else np.array([np.cos(b * 2.4), np.sin(b * 2.4)])
                    pos[a] -= unit * (1 - dist) / 2
                    pos[b] += unit * (1 - dist) / 2
                    moved = True
        if not moved:
            break
    return pos * [gap_x, gap_y]

def add_number_markers(fig, per, cx, cy, gap=None):
    """プロットそのものを背番号入りの丸にする(gapを指定すると重なりをずらす)"""
    real = per[[cx, cy]].to_numpy(dtype=float)
    shown = spread_points(real, *gap) if gap else real
    for (_, r), (x, y) in zip(per.iterrows(), shown):
        name = r['Player Name']
        fig.add_trace(go.Scatter(
            x=[float(x)], y=[float(y)], mode='markers+text', name=name,
            text=[f"<b>{player_number(name)}</b>"], textposition='middle center', textfont=dict(color='white', size=11),
            marker=dict(size=23, color='#14457a' if PLAYER_HANDS.get(name) == "左" else '#c8102e', line=dict(width=1.5, color='white')),
            hovertext=f"{name}<br>{float(r[cx]):.2f}m / 高さ {float(r[cy]):.2f}m", hoverinfo='text'))

def add_team_lines(fig, x, y):
    """チーム平均は番号を隠さないように点線で表示"""
    if pd.isna(x) or pd.isna(y):
        return
    style = dict(color='rgba(20,33,61,.45)', width=1.5, dash='dash')
    fig.add_vline(x=x, line=style)
    fig.add_hline(y=y, line=style)
    fig.add_trace(go.Scatter(x=[None], y=[None], mode='lines', line=style, name=f'チーム平均（点線） {x:.2f}m / {y:.2f}m'))

def render_home_page():
    """ホーム画面"""
    st.markdown('<div class="page-banner">🏠 ホーム ｜ チームデータ</div>', unsafe_allow_html=True)
    raw = visible_df()
    if raw.empty or 'Player Name' not in raw.columns or 'Pitch Type' not in raw.columns:
        st.info("表示できるデータがまだ登録されていません。")
        return

    df = prepare_data(raw)
    render_featured_player(df)
    st.divider()

    trackman = trackman_only(df)
    left = trackman['Player Name'].map(PLAYER_HANDS).eq("左")
    trackman.loc[left, 'HB'] = -trackman.loc[left, 'HB']  # 左投手は右投手換算

    def team_mean(data, col):
        """投手ごとの平均 → その平均(球数の多い投手に偏らないようにする)"""
        means = data.dropna(subset=[col]).groupby('Player Name')[col].mean()
        return float(means.mean()) if not means.empty else np.nan

    release = trackman[~trackman['Player Name'].astype(str).str.contains("ヴァデルナ")].dropna(subset=['RelHeight', 'RelSide']).copy()
    release['RelSide'] = release['RelSide'].abs()
    fb_velo = team_mean(df[df['Pitch Type'] == 'Fastball'], 'Velocity')
    avg_rh, avg_rs = team_mean(release, 'RelHeight'), team_mean(release, 'RelSide')
    avg_ext = team_mean(trackman, 'Extension')

    cards = [("ストレート平均球速", fb_velo, "km/h", 1, "#c8102e,#f2545b"),
             ("平均リリース高さ", avg_rh, "m", 2, "#14457a,#2f80d0"),
             ("平均リリース横位置", avg_rs, "m", 2, "#0f7a5a,#2bb58a"),
             ("平均エクステンション", avg_ext, "m", 2, "#5b2a86,#9b59d0")]
    for col, (label, val, unit, digits, grad) in zip(st.columns(4), cards):
        shown = "–" if pd.isna(val) else f"{val:.{digits}f}"
        col.markdown(f'<div class="kpi" style="background:linear-gradient(135deg,{grad})"><div class="label">{label}</div><div class="value">{shown}<span class="unit">{unit}</span></div></div>', unsafe_allow_html=True)

    # 球種別のチーム平均
    def by_pitch(data, col):
        per_player = data.dropna(subset=[col, 'Pitch Type']).groupby(['Pitch Type', 'Player Name'])[col].mean()
        return per_player.groupby(level=0).mean()

    pts = sort_pitch_types(df['Pitch Type'].dropna().unique().tolist())
    table = pd.DataFrame({
        'Pitch Type': pts,
        '平均球速': by_pitch(df, 'Velocity').reindex(pts).values,
        '縦変化量 (VB)': by_pitch(trackman, 'VB').reindex(pts).values,
        '横変化量 (HB)': by_pitch(trackman, 'HB').reindex(pts).values,
    })
    st.subheader("⚾ 球種別チーム平均（球速・変化量）")
    render_summary_table(table)
    st.caption("投手ごとの平均をさらに平均した値。変化量・リリース・エクステンションはTrackmanデータで、横変化量は左投手を右投手換算。")
    render_rankings(df)

    c1, c2 = st.columns(2)
    with c1:
        st.write("▼ チーム平均 球速 [km/h]")
        velo = table.dropna(subset=['平均球速']).iloc[::-1]
        fig = go.Figure()
        for _, r in velo.iterrows():
            fig.add_trace(go.Bar(x=[r['平均球速']], y=[r['Pitch Type']], orientation='h', name=r['Pitch Type'],
                                 marker=dict(color=get_pitch_color(r['Pitch Type'])), text=[f"<b>{r['平均球速']:.1f}</b>"],
                                 textposition='outside', textfont=dict(color='#000000', size=15), cliponaxis=False))
        upper = velo['平均球速'].max() if not velo.empty else 150
        fig.update_layout(height=520, margin=dict(l=10, r=50, t=10, b=10), plot_bgcolor='white',
                          legend=dict(orientation='h', yanchor='top', y=-0.08, xanchor='center', x=0.5),
                          xaxis=dict(range=[0, upper * 1.12], gridcolor='#e8ecf3'))
        show_chart(fig, "home_velo")
    with c2:
        st.write("▼ チーム平均 変化量（右投手換算）")
        fig = go.Figure()
        add_movement_backdrop(fig)
        for _, r in table.dropna(subset=['縦変化量 (VB)', '横変化量 (HB)']).iterrows():
            pt = r['Pitch Type']
            add_glow_points(fig, [r['横変化量 (HB)']], [r['縦変化量 (VB)']], get_pitch_symbol(pt), get_pitch_color(pt), pt, size=17,
                            hovertext=[f"{pt}<br>HB {r['横変化量 (HB)']:.1f}cm / VB {r['縦変化量 (VB)']:.1f}cm"])
        style_movement_fig(fig)
        show_chart(fig, "home_movement")

    nudge = st.checkbox("重なる背番号を少しずらして表示（外すと実際の位置）", value=True, key="home_nudge")
    c3, c4 = st.columns(2)
    with c3:
        st.write("▼ チーム平均 リリース位置（投手目線・右投手換算）")
        # 図には全投手を表示(チーム平均の計算対象は今まで通り)
        shown = trackman.dropna(subset=['RelHeight', 'RelSide']).copy()
        shown['RelSide'] = shown['RelSide'].abs()
        per = shown.groupby('Player Name')[['RelSide', 'RelHeight']].mean().reset_index()
        if not per.empty:
            fig = go.Figure()
            add_sky_backdrop(fig)
            add_pitcher_url_background(fig, True)
            add_team_lines(fig, avg_rs, avg_rh)
            add_number_markers(fig, per, 'RelSide', 'RelHeight', gap=(0.065, 0.065) if nudge else None)
            style_release_fig(fig, [0.0, max(1.2, float(per['RelSide'].max()) + 0.15)],
                              [min(1.0, float(per['RelHeight'].min()) - 0.15), max(2.2, float(per['RelHeight'].max()) + 0.15)])
            fig.update_layout(height=600)
            show_chart(fig, "home_release")
    with c4:
        st.write("▼ チーム平均 エクステンション")
        per = trackman.dropna(subset=['Extension', 'RelHeight']).groupby('Player Name')[['Extension', 'RelHeight']].mean().reset_index()
        if not per.empty:
            fig = build_extension_fig()
            add_team_lines(fig, float(per['Extension'].mean()), float(per['RelHeight'].mean()))
            add_number_markers(fig, per, 'Extension', 'RelHeight', gap=(0.10, 0.11) if nudge else None)
            fig.update_layout(height=600)
            show_chart(fig, "home_extension")
    st.caption("図をドラッグで囲むと拡大、ダブルクリックで元に戻ります。凡例を押すと選手ごとに表示を切り替えられます。")

    # 各投手の投球割合
    st.divider()
    st.subheader("🥧 各投手の投球割合（登録されている全データの球数）")
    pie_df = df.dropna(subset=['Pitch Type'])
    players = sorted(pie_df['Player Name'].unique())
    for i in range(0, len(players), 3):
        for j, (col, name) in enumerate(zip(st.columns(3), players[i:i + 3])):
            counts = pie_df[pie_df['Player Name'] == name]['Pitch Type'].value_counts()
            order = sort_pitch_types(counts.index.tolist())
            fig = go.Figure(go.Pie(
                labels=order, values=[int(counts[p]) for p in order], hole=0.52, sort=False, direction='clockwise',
                marker=dict(colors=[get_pitch_color(p) for p in order], line=dict(color='white', width=3)),
                textinfo='percent', textposition='inside',
                hovertemplate="%{label}<br>%{value}球 (%{percent})<extra></extra>"
            ))
            fig.update_layout(
                title=dict(text=f"<b>{name}</b>", x=0.5, xanchor='center'),
                height=360, margin=dict(l=10, r=10, t=50, b=10),
                annotations=[dict(text=f"<b>{int(counts.sum())}</b><br>球", x=0.5, y=0.5, showarrow=False, font=dict(size=20))],
                legend=dict(orientation='h', y=-0.05, x=0.5, xanchor='center')
            )
            with col:
                show_chart(fig, f"home_pie_{i + j}")

def render_spin_image(valid_df, c_dir, c_rev, c_eff, is_right_hand, sel_type=None, compact=False):
    """平均回転数・回転軸・回転効率から回転イメージを描画する"""
    if sel_type is None:
        available_types = sort_pitch_types(valid_df['Pitch Type'].dropna().unique().tolist())
        sel_type = st.selectbox("球種を選択して回転を確認:", available_types, key="pitch_viz_select")
    subset = valid_df[valid_df['Pitch Type'] == sel_type]

    # 回転軸(時計表記)は円周上の平均をとる(11:50と0:10の平均が6:00にならないように)
    degs = [time_to_degrees(v) for v in subset[c_dir] if re.match(r"\d+:\d+", str(v))]
    if not degs:
        st.info("ℹ️ この球種の回転軸データ（時:分の形式）がありません。")
        return
    rads = np.deg2rad(degs)
    tilt_deg = float(np.rad2deg(np.arctan2(np.sin(rads).mean(), np.cos(rads).mean())) % 360)
    minutes = int(round(tilt_deg * 2)) % 720
    tilt_str = f"{(minutes // 60) or 12}:{minutes % 60:02d}"

    avg_rpm = float(subset[c_rev].mean())
    avg_eff = float(subset[c_eff].mean()) if c_eff in subset.columns else np.nan
    eff_known = not np.isnan(avg_eff)
    eff = float(np.clip(avg_eff if eff_known else 100.0, 0, 100)) / 100.0

    cards = [("平均回転数", f"{avg_rpm:.0f}", "rpm"), ("平均回転軸", tilt_str, ""),
             ("平均回転効率", f"{eff * 100:.1f}" if eff_known else "–", "%"), ("対象球数", f"{len(subset)}", "球")]
    color = get_pitch_color(sel_type)
    slots = list(st.columns(2)) + list(st.columns(2)) if compact else st.columns(4)
    for col, (label, val, unit) in zip(slots, cards):
        col.markdown(f'<div class="kpi" style="background:#0b1f3a;border-bottom:5px solid {color}"><div class="label">{label}</div><div class="value">{val}<span class="unit">{unit}</span></div></div>', unsafe_allow_html=True)
    if not eff_known:
        st.caption("回転効率のデータがないため、100%として描いています。")

    # 投手目線の座標系: x=右, y=上, z=手前(投手側)。ボールは -z 方向へ進む
    theta = np.deg2rad(tilt_deg)
    gyro = np.sqrt(max(0.0, 1 - eff ** 2))
    axis = [float(eff * np.cos(theta)), float(-eff * np.sin(theta)), float(-gyro if is_right_hand else gyro)]

    page = """
<div style="font-family:sans-serif;background:radial-gradient(circle at 50% 40%,#1d3d6b,#081426);border-radius:16px;padding:12px;text-align:center;color:#fff">
  <div id="btns"></div>
  <canvas id="cv" style="width:100%;max-width:560px;aspect-ratio:1/1"></canvas>
  <div style="font-size:12px;opacity:.8">投手目線・フォーシーム回転 ｜ <span style="color:#ffd166">黄：回転軸</span> ｜ <span style="color:#5ee6ff">水色：回転軸(時計表記)の向き</span></div>
</div>
<script>
(function(){
  var AXIS = __AXIS__, RPM = __RPM__, TILT = __TILT__;
  var cv = document.getElementById('cv'), g = cv.getContext('2d'), S = 1120;
  cv.width = S; cv.height = S;
  var C = S/2, R = S*0.30, slow = 1/40, angle = 0, last = null;
  [['超スロー (1/150)', 1/150], ['スロー (1/40)', 1/40], ['実速', 1], ['停止', 0]].forEach(function(o){
    var b = document.createElement('button');
    b.textContent = o[0];
    b.style.cssText = 'margin:4px;padding:6px 14px;border-radius:20px;border:1px solid #fff;cursor:pointer;background:' + (o[1]===slow?'#fff':'transparent') + ';color:' + (o[1]===slow?'#081426':'#fff');
    b.onclick = function(){
      slow = o[1];
      Array.prototype.forEach.call(b.parentNode.children, function(x){ x.style.background='transparent'; x.style.color='#fff'; });
      b.style.background='#fff'; b.style.color='#081426';
    };
    document.getElementById('btns').appendChild(b);
  });

  function norm(v){ var n = Math.hypot(v[0],v[1],v[2]) || 1; return [v[0]/n, v[1]/n, v[2]/n]; }
  function cross(a,b){ return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]; }
  function seam(t){ var a=0.7, b=0.3, k=2*Math.sqrt(a*b);
    return [a*Math.cos(t)+b*Math.cos(3*t), k*Math.sin(2*t), a*Math.sin(t)-b*Math.sin(3*t)]; }

  var k = norm(AXIS);
  // フォーシーム: 縫い目の曲線の対称軸(y)を回転軸に合わせる
  var e1 = norm(cross(k, Math.abs(k[2]) < 0.9 ? [0,0,1] : [0,1,0])), e3 = cross(e1, k);
  function grip(p){ return [p[0]*e1[0]+p[1]*k[0]+p[2]*e3[0], p[0]*e1[1]+p[1]*k[1]+p[2]*e3[1], p[0]*e1[2]+p[1]*k[2]+p[2]*e3[2]]; }
  var line = [], stitches = [], i, N = 108;
  for(i=0;i<=360;i++) line.push(grip(seam(i/360*2*Math.PI)));
  for(i=0;i<N;i++){
    var t = i/N*2*Math.PI, p = seam(t), q = seam(t+0.001);
    var T = norm([q[0]-p[0], q[1]-p[1], q[2]-p[2]]), B = norm(cross(p,T));
    [1,-1].forEach(function(s){
      stitches.push([ grip(norm([p[0]-T[0]*0.015+B[0]*0.018*s, p[1]-T[1]*0.015+B[1]*0.018*s, p[2]-T[2]*0.015+B[2]*0.018*s])),
                      grip(norm([p[0]+T[0]*0.040+B[0]*0.085*s, p[1]+T[1]*0.040+B[1]*0.085*s, p[2]+T[2]*0.040+B[2]*0.085*s])) ]);
    });
  }
  function rot(p, a){
    var c = Math.cos(a), s = Math.sin(a), d = (k[0]*p[0]+k[1]*p[1]+k[2]*p[2])*(1-c), x = cross(k,p);
    return [p[0]*c + x[0]*s + k[0]*d, p[1]*c + x[1]*s + k[1]*d, p[2]*c + x[2]*s + k[2]*d];
  }
  function XY(p, r){ return [C + p[0]*r, C - p[1]*r]; }
  function seg(a, b, color, w){ g.strokeStyle=color; g.lineWidth=w; g.lineCap='round';
    g.beginPath(); g.moveTo(a[0],a[1]); g.lineTo(b[0],b[1]); g.stroke(); }
  // 回転軸の棒はボールの表面(フォーシームで握った時の左右)から外側だけ
  function axisHalf(sign){
    var start = XY([k[0]*sign, k[1]*sign, k[2]*sign], R);
    var end = XY([k[0]*sign, k[1]*sign, k[2]*sign], R*1.45);
    seg(start, end, '#ffd166', 12);
    g.fillStyle='#ffd166'; g.beginPath(); g.arc(end[0], end[1], 14, 0, 7); g.fill();
    if(k[2]*sign > 0){ g.beginPath(); g.arc(start[0], start[1], 11, 0, 7); g.fill(); }  // 手前側の出口
  }
  function clock(){
    g.fillStyle='rgba(255,255,255,.55)'; g.font='30px sans-serif'; g.textAlign='center'; g.textBaseline='middle';
    for(var h=1; h<=12; h++){ var a=h*Math.PI/6; g.fillText(h, C+Math.sin(a)*R*1.62, C-Math.cos(a)*R*1.62); }
    var a2 = TILT*Math.PI/180, d=[Math.sin(a2), Math.cos(a2), 0];
    var from = XY(d, R*1.08), to = XY(d, R*1.42);
    seg(from, to, '#5ee6ff', 14);
    seg(to, XY([Math.sin(a2+0.07), Math.cos(a2+0.07), 0], R*1.30), '#5ee6ff', 14);
    seg(to, XY([Math.sin(a2-0.07), Math.cos(a2-0.07), 0], R*1.30), '#5ee6ff', 14);
  }
  function draw(){
    g.clearRect(0,0,S,S);
    clock();
    var front = k[2] >= 0 ? 1 : -1;
    axisHalf(-front);
    var gr = g.createRadialGradient(C-R*0.35, C-R*0.4, R*0.1, C, C, R);
    gr.addColorStop(0,'#ffffff'); gr.addColorStop(0.7,'#ece7dc'); gr.addColorStop(1,'#b9b2a3');
    g.fillStyle=gr; g.beginPath(); g.arc(C,C,R,0,7); g.fill();
    var i, a, b;
    for(i=1;i<line.length;i++){ a=rot(line[i-1],angle); b=rot(line[i],angle);
      if(a[2]>0 && b[2]>0) seg(XY(a,R), XY(b,R), '#c9bfae', 4); }
    for(i=0;i<stitches.length;i++){ a=rot(stitches[i][0],angle); b=rot(stitches[i][1],angle);
      if(a[2]>0 && b[2]>0) seg(XY(a,R), XY(b,R), '#c8102e', 9); }
    axisHalf(front);
  }
  function tick(ts){
    if(last !== null) angle = (angle + (RPM/60)*2*Math.PI * slow * Math.min(ts-last, 50)/1000) % (2*Math.PI);
    last = ts; draw(); requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
})();
</script>
"""
    page = page.replace("__AXIS__", json.dumps(axis)).replace("__RPM__", json.dumps(avg_rpm)).replace("__TILT__", json.dumps(tilt_deg))
    st.components.v1.html(page, height=660)


def add_month_points(fig, df_month, cx, cy, month_color_map, is_right_hand, xname, yname, unit, digits):
    """月(色) × 球種(形)の平均点。凡例で月・球種それぞれ表示を切り替えられる"""
    stats = df_month.groupby(['Month', 'Pitch Type']).agg({cx: 'mean', cy: 'mean'}).reset_index()
    for _, r in stats.iterrows():
        pt, month = r['Pitch Type'], r['Month']
        before = len(fig.data)
        add_glow_points(fig, [float(r[cx])], [float(r[cy])], get_pitch_symbol(pt, is_right_hand),
                        month_color_map.get(month, '#808080'), f"{month} {pt}", size=13, showlegend=False,
                        hovertext=[f"{month} {pt}<br>{xname}: {r[cx]:.{digits}f}{unit}<br>{yname}: {r[cy]:.{digits}f}{unit}"])
        for trace in fig.data[before:]:
            trace.meta = {'keys': [f"m:{month}", f"p:{pt}"]}
    for month in sorted(stats['Month'].unique()):
        fig.add_trace(go.Scatter(x=[None], y=[None], mode='markers', name=month, meta={'toggle': f"m:{month}"},
                                 marker=dict(size=12, color=month_color_map.get(month, '#808080'))))
    for pt in sort_pitch_types(stats['Pitch Type'].tolist()):
        fig.add_trace(go.Scatter(x=[None], y=[None], mode='markers', name=str(pt), meta={'toggle': f"p:{pt}"},
                                 marker=dict(size=12, symbol=get_pitch_symbol(pt, is_right_hand), color='#8a94a6')))

def add_release_spread(fig, valid_df, pts, c_rs, c_rh, is_right_hand):
    """球種別のリリース範囲(楕円)と日内の幅"""
    for pt in pts:
        group = valid_df[valid_df['Pitch Type'] == pt]
        mean_x, mean_y = float(group[c_rs].mean()), float(group[c_rh].mean())
        daily = group.groupby('Date').agg(w_cm=(c_rs, lambda s: (s.max() - s.min()) * 100),
                                          h_cm=(c_rh, lambda s: (s.max() - s.min()) * 100))
        avg_w = float(daily['w_cm'].mean()) if not daily.empty else 0.0
        avg_h = float(daily['h_cm'].mean()) if not daily.empty else 0.0
        std_x = group[c_rs].std() if len(group) > 1 else 0.03
        std_y = group[c_rh].std() if len(group) > 1 else 0.03
        rx = float(max(std_x * 1.8, 0.035) if not np.isnan(std_x) else 0.035)
        ry = float(max(std_y * 1.8, 0.035) if not np.isnan(std_y) else 0.035)
        color = get_pitch_color(pt)
        label = f"<b>{pt}</b> 左右{avg_w:.1f}cm / 高さ{avg_h:.1f}cm"
        add_ellipse(fig, mean_x, mean_y, rx, ry, color, label, 0.25)
        add_glow_points(fig, [mean_x], [mean_y], get_pitch_symbol(pt, is_right_hand), color, label, size=11)

def render_release_section_block(
    df_sub, c_rh, c_rs, c_vel, hand, is_right_hand,
    symbol_map_dict, category_orders_dict, month_color_map,
    team_display_rs, team_avg_rh, key_prefix
):
    """リリース位置セクション（全投球・球種別平均・球種別リリース範囲・月毎平均）を描画するヘルパー"""
    if c_rh not in df_sub.columns or c_rs not in df_sub.columns or df_sub[[c_rh, c_rs]].dropna().empty:
        st.info("ℹ️ この条件に該当するリリース位置データがありません。")
        return

    hover_items_rel = ['ID', 'Date', 'Data Type', c_vel, c_rh, c_rs]
    if 'Data Source' in df_sub.columns:
        hover_items_rel.append('Data Source')
    if 'BatterSide' in df_sub.columns:
        hover_items_rel.append('BatterSide')

    valid_rel_df = df_sub.dropna(subset=[c_rh, c_rs, 'Pitch Type'])
    if valid_rel_df.empty:
        st.info("ℹ️ この条件に該当するリリース位置データがありません。")
        return
    if not valid_rel_df.empty:
        min_x, max_x = valid_rel_df[c_rs].min(), valid_rel_df[c_rs].max()
        min_y, max_y = valid_rel_df[c_rh].min(), valid_rel_df[c_rh].max()
        if is_right_hand:
            x_range = [min(0.0, min_x - 0.1), max(1.2, max_x + 0.1)]
        else:
            x_range = [min(-1.2, min_x - 0.1), max(0.0, max_x + 0.1)]
        y_range = [min(1.0, min_y - 0.1), max(2.2, max_y + 0.1)]
    else:
        x_range = [0.0, 1.2] if is_right_hand else [-1.2, 0.0]
        y_range = [1.0, 2.2]

    def new_release_fig():
        fig = go.Figure()
        add_sky_backdrop(fig)
        add_pitcher_url_background(fig, is_right_hand)
        return fig

    ordered_pts = sort_pitch_types(valid_rel_df['Pitch Type'].unique().tolist())
    grouped_pt = {pt: grp for pt, grp in valid_rel_df.groupby('Pitch Type')}

    row1_col1, row1_col2 = st.columns(2)

    with row1_col1:
        st.write("▼ 全投球リリース位置")
        fig_rel_all = new_release_fig()
        for pt in ordered_pts:
            grp = grouped_pt[pt]
            hover = ["<br>".join([str(pt)] + [f"{c}: {row[c]}" for c in hover_items_rel if c in grp.columns]) for _, row in grp.iterrows()]
            add_glow_points(fig_rel_all, grp[c_rs], grp[c_rh], get_pitch_symbol(pt, is_right_hand), get_pitch_color(pt), pt, size=9, hovertext=hover)
        add_team_star(fig_rel_all, team_display_rs, team_avg_rh)
        style_release_fig(fig_rel_all, x_range, y_range)
        show_chart(fig_rel_all, f"{key_prefix}_rel_all")

    with row1_col2:
        st.write("▼ 球種別平均リリース位置")
        fig_rel_avg = new_release_fig()
        for pt in ordered_pts:
            mx, my = float(grouped_pt[pt][c_rs].mean()), float(grouped_pt[pt][c_rh].mean())
            add_glow_points(fig_rel_avg, [mx], [my], get_pitch_symbol(pt, is_right_hand), get_pitch_color(pt), pt, size=17,
                            hovertext=[f"{pt}<br>高さ: {my:.2f}m<br>左右: {mx:.2f}m"])
        add_team_star(fig_rel_avg, team_display_rs, team_avg_rh)
        style_release_fig(fig_rel_avg, x_range, y_range)
        show_chart(fig_rel_avg, f"{key_prefix}_rel_avg")

    row2_col1, row2_col2 = st.columns(2)

    with row2_col1:
        st.write("▼ 球種別リリース範囲（日内ばらつきの平均）")
        fig_rel_range = new_release_fig()
        add_release_spread(fig_rel_range, valid_rel_df, ordered_pts, c_rs, c_rh, is_right_hand)
        style_release_fig(fig_rel_range, x_range, y_range)
        show_chart(fig_rel_range, f"{key_prefix}_rel_range")

    with row2_col2:
        st.write("▼ 月毎の平均リリース位置（色＝月 / 形＝球種）")
        df_rel_month = valid_rel_df.dropna(subset=['Date']).copy()
        if not df_rel_month.empty:
            df_rel_month['Month'] = pd.to_datetime(df_rel_month['Date']).dt.strftime('%Y-%m')
            fig_rel_month = new_release_fig()
            add_month_points(fig_rel_month, df_rel_month, c_rs, c_rh, month_color_map, is_right_hand, "左右", "高さ", "m", 2)
            add_team_star(fig_rel_month, team_display_rs, team_avg_rh)
            style_release_fig(fig_rel_month, x_range, y_range)
            show_chart(fig_rel_month, linked=True)
        else:
            st.info("ℹ️ 月別に表示できるデータがありません。")


def render_extension_section_block(
    df_sub, c_ext, c_rh, c_vel, is_right_hand,
    symbol_map_dict, category_orders_dict, month_color_map, key_prefix
):
    """エクステンション分析セクションを描画するヘルパー"""
    if c_ext not in df_sub.columns or c_rh not in df_sub.columns or df_sub[[c_ext, c_rh]].dropna().empty:
        st.info("ℹ️ この条件に該当するエクステンションデータがありません。")
        return

    ext_col1, ext_col2 = st.columns(2)

    hover_items_ext = ['ID', 'Date', 'Data Type', c_vel, c_ext, c_rh]
    if 'Data Source' in df_sub.columns:
        hover_items_ext.append('Data Source')
    if 'BatterSide' in df_sub.columns:
        hover_items_ext.append('BatterSide')

    valid_ext_df = df_sub.dropna(subset=[c_ext, c_rh, 'Pitch Type'])
    ordered_pts = sort_pitch_types(valid_ext_df['Pitch Type'].unique().tolist())

    with ext_col1:
        st.write("▼ プレート起点のエクステンション × リリース高さ（全投球）")
        fig_ext_scatter = build_extension_fig()
        for pt in ordered_pts:
            grp = valid_ext_df[valid_ext_df['Pitch Type'] == pt]
            hover = ["<br>".join([str(pt)] + [f"{c}: {row[c]}" for c in hover_items_ext if c in grp.columns]) for _, row in grp.iterrows()]
            add_glow_points(fig_ext_scatter, grp[c_ext], grp[c_rh], get_pitch_symbol(pt, is_right_hand), get_pitch_color(pt), pt, size=9, hovertext=hover)
        show_chart(fig_ext_scatter, f"{key_prefix}_ext_scatter")

    with ext_col2:
        st.write("▼ 球種別平均（エクステンション × リリース高さ）")
        fig_ext_avg = build_extension_fig()
        for pt in ordered_pts:
            grp = valid_ext_df[valid_ext_df['Pitch Type'] == pt]
            mx, my = float(grp[c_ext].mean()), float(grp[c_rh].mean())
            color = get_pitch_color(pt)
            fig_ext_avg.add_trace(go.Scatter(x=[mx, mx], y=[0, my], mode='lines', line=dict(color=color, width=2, dash="dot"),
                                             legendgroup=f"{pt} {mx:.2f}m", showlegend=False, hoverinfo='skip'))
            add_glow_points(fig_ext_avg, [mx], [my], get_pitch_symbol(pt, is_right_hand), color, f"{pt} {mx:.2f}m", size=16,
                            hovertext=[f"{pt}<br>エクステンション: {mx:.2f}m<br>高さ: {my:.2f}m"])
        show_chart(fig_ext_avg, f"{key_prefix}_ext_avg")

    # --- 📏 月毎のエクステンション分析グラフ ---
    st.divider()
    st.write("▼ エクステンション推移（全投球の推移 ＆ 月別平均）")

    df_ext_trend = df_sub.dropna(subset=[c_ext, 'Date', 'Pitch Type']).copy()
    df_ext_trend['Month'] = pd.to_datetime(df_ext_trend['Date']).dt.strftime('%Y-%m')
    trend_pts = sort_pitch_types(df_ext_trend['Pitch Type'].unique().tolist())

    ext_sub_col1, ext_sub_col2 = st.columns(2)

    with ext_sub_col1:
        st.write("▼ 個別投球プロット（各日の何球目か / 色＝球種、点線＝球種平均）")
        fig_ext_all_plot = go.Figure()
        last_no = int(df_ext_trend['Pitch_No'].max()) if not df_ext_trend.empty else 1
        for pt in trend_pts:
            grp = df_ext_trend[df_ext_trend['Pitch Type'] == pt]
            color = get_pitch_color(pt)
            hover = [f"{pt}<br>{d} {n}球目<br>{v:.2f}m" for d, n, v in zip(grp['Date'], grp['Pitch_No'], grp[c_ext])]
            add_glow_points(fig_ext_all_plot, grp['Pitch_No'], grp[c_ext], get_pitch_symbol(pt, is_right_hand), color, pt, size=9, hovertext=hover)
            mean_v = float(grp[c_ext].mean())
            fig_ext_all_plot.add_trace(go.Scatter(x=[1, last_no], y=[mean_v, mean_v], mode='lines', legendgroup=pt, showlegend=False,
                                                  hoverinfo='skip', line=dict(color=color, width=1.5, dash="dot")))
        fig_ext_all_plot.update_layout(
            plot_bgcolor='#f7f9fd', height=460, margin=dict(l=10, r=10, t=10, b=10),
            legend=dict(orientation='h', yanchor='top', y=-0.16, xanchor='center', x=0.5),
            yaxis=dict(gridcolor='white', title='エクステンション [m]'),
            xaxis=dict(gridcolor='white', title='その日の何球目')
        )
        show_chart(fig_ext_all_plot, f"{key_prefix}_ext_all_plot")

    with ext_sub_col2:
        st.write("▼ 月別の平均（投手の図の中にプロット）")
        month_avg = df_ext_trend.dropna(subset=[c_rh]).groupby('Month')[[c_ext, c_rh]].mean().reset_index()
        fig_ext_month = build_extension_fig()
        fig_ext_month.add_trace(go.Scatter(x=month_avg[c_ext].tolist(), y=month_avg[c_rh].tolist(), mode='lines', showlegend=False,
                                           hoverinfo='skip', line=dict(color='rgba(20,33,61,.45)', width=2), meta={'role': 'path'}))
        for _, r in month_avg.iterrows():
            before = len(fig_ext_month.data)
            add_glow_points(fig_ext_month, [float(r[c_ext])], [float(r[c_rh])], 'circle', month_color_map.get(r['Month'], '#808080'),
                            f"{r['Month']}  {r[c_ext]:.2f}m", size=15,
                            hovertext=[f"{r['Month']}<br>エクステンション: {r[c_ext]:.2f}m<br>高さ: {r[c_rh]:.2f}m"])
            fig_ext_month.data[before].meta = {'keys': [f"m:{r['Month']}"]}
            fig_ext_month.data[before + 1].meta = {'toggle': f"m:{r['Month']}", 'keys': [f"m:{r['Month']}"], 'anchor': True}
        show_chart(fig_ext_month, linked=True)


def render_sheet_5zone_vra_movement_section(
    df_vra_source, c_vra, c_vb, c_hb, c_vel, is_right_hand, category_orders_dict
):
    """シートBT限定：5つの投球高さゾーン別の縦リリース角度と球種変化量を表示する"""
    st.markdown("---")
    st.markdown("#### 🎯 シートBT限定：投球高さ5ゾーン別の縦リリース角度 ＆ 球種変化量")

    zoned_df, rule_desc = assign_5_pitch_height_zones(df_vra_source, vra_col=c_vra)
    if zoned_df.empty:
        st.info("ℹ️ 投球高さゾーン分類に必要なデータがありません。")
        return

    st.caption(f"分類基準: {rule_desc}")

    # 1. 全5ゾーン × 球種別のサマリーテーブル
    summary_rows = []
    for z_label in ZONE_LABELS_5:
        z_sub = zoned_df[zoned_df['HeightZone'] == z_label]
        if z_sub.empty:
            continue
        for pt in sort_pitch_types(z_sub['Pitch Type'].dropna().unique().tolist()):
            pt_sub = z_sub[z_sub['Pitch Type'] == pt]
            row = {
                "投球位置": z_label,
                "球種": pt,
                "球数": len(pt_sub),
                "縦リリース角度 (°)": pt_sub[c_vra].mean() if c_vra in pt_sub.columns else np.nan,
                "縦変化量 VB (cm)": pt_sub[c_vb].mean() if c_vb in pt_sub.columns else np.nan,
                "横変化量 HB (cm)": pt_sub[c_hb].mean() if c_hb in pt_sub.columns else np.nan,
                "平均球速 (km/h)": pt_sub[c_vel].mean() if c_vel in pt_sub.columns else np.nan
            }
            summary_rows.append(row)

    if summary_rows:
        summary_5z_df = pd.DataFrame(summary_rows)
        st.write("▼ 投球位置 × 球種別 平均一覧表")
        st.dataframe(
            summary_5z_df.style.format({
                "縦リリース角度 (°)": "{:.2f}",
                "縦変化量 VB (cm)": "{:.1f}",
                "横変化量 HB (cm)": "{:.1f}",
                "平均球速 (km/h)": "{:.1f}"
            }),
            use_container_width=True,
            hide_index=True
        )

    # 2. 各ゾーンごとの縦リリース角度＆変化量マップ（HB × VB）表示
    for z_idx, z_label in enumerate(ZONE_LABELS_5):
        z_sub = zoned_df[zoned_df['HeightZone'] == z_label].copy()
        st.markdown(f"**【{z_label}】** （{len(z_sub)}球）")
        if z_sub.empty:
            st.info(f"ℹ️ 「{z_label}」に該当する投球データはありません。")
            continue

        z_col1, z_col2 = st.columns(2)

        with z_col1:
            z_vra_avg = z_sub.dropna(subset=[c_vra]).groupby('Pitch Type').agg({c_vra: 'mean'}).reset_index()
            if not z_vra_avg.empty:
                fig_z_vra = px.bar(
                    z_vra_avg,
                    x='Pitch Type',
                    y=c_vra,
                    color='Pitch Type',
                    text_auto='.2f',
                    title=f"{z_label}：球種別 平均 縦リリース角度 [°]",
                    labels={'Pitch Type': '球種', c_vra: '平均 縦リリース角度 [°]'},
                    color_discrete_map=COLOR_MAP_PITCH,
                    category_orders=category_orders_dict
                )
                fig_z_vra.add_hline(y=0, line_dash="dash", line_color="gray")
                fig_z_vra.update_layout(
                    plot_bgcolor='white',
                    height=380,
                    showlegend=False,
                    xaxis=dict(gridcolor='lightgray'),
                    yaxis=dict(gridcolor='lightgray')
                )
                show_chart(fig_z_vra, f"sheet_5z_vra_{z_idx}")

        with z_col2:
            if c_hb in z_sub.columns and c_vb in z_sub.columns and not z_sub[[c_hb, c_vb]].dropna().empty:
                z_mov_avg = z_sub.dropna(subset=[c_hb, c_vb]).groupby('Pitch Type').agg({
                    c_hb: 'mean',
                    c_vb: 'mean',
                    c_vra: 'mean'
                }).reset_index()
                z_mov_avg = add_symbol_column(z_mov_avg, is_right_hand)
                z_sym_map = {s: s for s in z_mov_avg['Symbol'].unique()}

                fig_z_mov = px.scatter(
                    z_mov_avg,
                    x=c_hb,
                    y=c_vb,
                    color='Pitch Type',
                    symbol='Symbol',
                    symbol_map=z_sym_map,
                    range_x=[-70, 70],
                    range_y=[-70, 70],
                    title=f"{z_label}：球種別 平均変化量マップ (HB × VB)",
                    labels={c_hb: '横変化量 HB [cm]', c_vb: '縦変化量 VB [cm]', 'Pitch Type': '球種'},
                    color_discrete_map=COLOR_MAP_PITCH,
                    category_orders=category_orders_dict,
                    hover_data=['Pitch Type', c_hb, c_vb, c_vra]
                )
                fig_z_mov.update_traces(marker=dict(size=15))
                fig_z_mov.add_hline(y=0, line_dash="dash", line_color="black")
                fig_z_mov.add_vline(x=0, line_dash="dash", line_color="black")
                fig_z_mov.update_layout(
                    plot_bgcolor='white',
                    height=380,
                    yaxis=dict(scaleanchor="x", scaleratio=1, gridcolor='lightgray'),
                    xaxis=dict(gridcolor='lightgray')
                )
                show_chart(fig_z_mov, f"sheet_5z_mov_{z_idx}")
            else:
                st.info("ℹ️ このゾーンの変化量（HB / VB）データがありません。")


def render_compare_table(data, name_a, name_b):
    """2投手を球種ごとに並べた比較表"""
    metrics = [("球数", None, "{:.0f}"), ("平均球速", 'Velocity', "{:.1f}"), ("最高球速", 'Velocity', "{:.1f}"),
               ("回転数", 'Spin Rate', "{:.0f}"), ("回転効率(%)", 'Spin Efficiency', "{:.1f}"), ("縦変化量", 'VB', "{:.1f}"),
               ("横変化量", 'HB', "{:.1f}"), ("リリース高さ", 'RelHeight', "{:.2f}"), ("リリース横", 'RelSide', "{:.2f}"),
               ("エクステンション", 'Extension', "{:.2f}")]
    frames = {}
    for name in (name_a, name_b):
        own = data[data['Player Name'] == name]
        frames[name] = (own, trackman_only(own), spin_source(own))
    pts = sort_pitch_types(data[data['Player Name'].isin([name_a, name_b])]['Pitch Type'].dropna().unique().tolist())
    head = "<th>球種</th><th>投手</th>" + "".join(f"<th>{m[0]}</th>" for m in metrics)
    body = ""
    for pt in pts:
        color = get_pitch_color(pt)
        text_color = "#14213d" if color.upper() == "#FFD700" else "#fff"
        for idx, name in enumerate((name_a, name_b)):
            own, track, spin = (f[f['Pitch Type'] == pt] for f in frames[name])
            cells = f'<td rowspan="2"><span class="badge" style="background:{color};color:{text_color}">{html.escape(str(pt))}</span></td>' if idx == 0 else ""
            cells += f'<td style="font-weight:700;color:{"#c8102e" if idx == 0 else "#14457a"}">{html.escape(name)}</td>'
            for label, col, fmt in metrics:
                if col is None:
                    value = len(own)
                elif col in ('VB', 'HB', 'RelHeight', 'RelSide', 'Extension'):
                    value = track[col].mean()
                elif col in ('Spin Rate', 'Spin Efficiency'):
                    value = spin[col].mean()
                else:
                    value = own[col].max() if label == "最高球速" else own[col].mean()
                cells += f"<td>{'–' if pd.isna(value) else fmt.format(value)}</td>"
            style = ' style="border-bottom:3px solid #0b1f3a"' if idx == 1 else ""
            body += f"<tr{style}>{cells}</tr>"
    st.markdown(f'<div class="tbl-wrap"><table class="stat"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>', unsafe_allow_html=True)

def render_compare_page():
    st.markdown('<div class="page-banner">⚖️ 比較分析</div>', unsafe_allow_html=True)
    raw = visible_df()
    if raw.empty or 'Player Name' not in raw.columns:
        st.info("表示できるデータがまだ登録されていません。")
        return
    data = prepare_data(raw)
    players = sorted(data['Player Name'].unique())
    mine = my_player()
    first = players.index(mine) if mine in players else 0
    sel1, sel2 = st.columns(2)
    name_a = sel1.selectbox("投手A", players, index=first, key="cmp_a")
    name_b = sel2.selectbox("投手B", players, index=(first + 1) % len(players), key="cmp_b")
    # 写真 ｜ 能力図 VS 能力図 ｜ 写真
    team = team_scores(data)
    photo_a, radar_a, vs, radar_b, photo_b = st.columns([1.15, 1.6, 0.3, 1.6, 1.15], vertical_alignment="center")
    for name, photo_col, radar_col, color, key in ((name_a, photo_a, radar_a, "#ff3b5c", "cmp_radar_a"),
                                                   (name_b, photo_b, radar_b, "#35d0ff", "cmp_radar_b")):
        with photo_col:
            show_photo(name, height=300)
            st.markdown(f"<div style='text-align:center;font-weight:800;margin-top:6px'>{html.escape(name)}</div>", unsafe_allow_html=True)
        with radar_col:
            base, pos, spin = split_sources(data[data['Player Name'] == name])
            render_ability_chart(base, pos, spin, key, team=team, color=color, compact=True)
    vs.markdown("<div style='text-align:center;font-size:34px;font-weight:900;font-style:italic;color:#ff3b5c'>VS</div>", unsafe_allow_html=True)

    st.subheader("📊 基本データ比較（全期間）")
    render_compare_table(data, name_a, name_b)
    st.caption("変化量・リリース・エクステンションはTrackman、回転はRapsodo優先のデータです。")

    sides = []
    for name in (name_a, name_b):
        own = data[data['Player Name'] == name]
        sides.append((name, PLAYER_HANDS.get(name, "右") == "右", trackman_only(own), spin_source(own)))

    st.divider()
    show_all = st.radio("変化量・リリース位置・エクステンションの表示", ["平均", "全投球"], horizontal=True, key="cmp_mode") == "全投球"

    def pitch_traces(fig, frame, cx, cy, right):
        valid = frame.dropna(subset=['Pitch Type', cx, cy])
        pts = sort_pitch_types(valid['Pitch Type'].unique().tolist())
        for pt in pts:
            grp = valid[valid['Pitch Type'] == pt]
            if show_all:
                add_glow_points(fig, grp[cx], grp[cy], get_pitch_symbol(pt, right), get_pitch_color(pt), pt, size=9)
            else:
                mx, my = float(grp[cx].mean()), float(grp[cy].mean())
                add_glow_points(fig, [mx], [my], get_pitch_symbol(pt, right), get_pitch_color(pt), pt, size=16,
                                hovertext=[f"{pt}<br>{mx:.2f} / {my:.2f}"])

    st.subheader("📈 変化量マップ")
    for i, (col, (name, right, track, _)) in enumerate(zip(st.columns(2), sides)):
        with col:
            st.write(f"▼ {name}")
            fig = go.Figure()
            add_movement_backdrop(fig)
            means = track.dropna(subset=['Pitch Type', 'HB', 'VB']).groupby('Pitch Type')[['HB', 'VB']].mean()
            linked = not show_all and not means.empty
            if linked:
                add_average_points(fig, means, 'HB', 'VB', sort_pitch_types(means.index.tolist()), right)
            else:
                pitch_traces(fig, track, 'HB', 'VB', right)
            style_movement_fig(fig)
            show_chart(fig, f"cmp_mov_{i}", linked=linked)

    both = pd.concat([s[2] for s in sides]).dropna(subset=['RelSide', 'RelHeight'])
    reach = max(1.2, float(both['RelSide'].abs().max()) + 0.1) if not both.empty else 1.2
    y_range = [min(1.0, float(both['RelHeight'].min()) - 0.1), max(2.2, float(both['RelHeight'].max()) + 0.1)] if not both.empty else [1.0, 2.2]

    def release_figs(title, key, draw):
        st.subheader(title)
        for i, (col, (name, right, track, _)) in enumerate(zip(st.columns(2), sides)):
            with col:
                st.write(f"▼ {name}")
                fig = go.Figure()
                add_sky_backdrop(fig)
                add_pitcher_url_background(fig, right)
                draw(fig, track, right)
                style_release_fig(fig, [0.0, reach] if right else [-reach, 0.0], y_range)
                show_chart(fig, f"{key}_{i}")

    def draw_spread(fig, track, right):
        valid = track.dropna(subset=['Pitch Type', 'RelSide', 'RelHeight'])
        add_release_spread(fig, valid, sort_pitch_types(valid['Pitch Type'].unique().tolist()), 'RelSide', 'RelHeight', right)

    release_figs("📍 リリース位置（投手目線）", "cmp_rel", lambda fig, track, right: pitch_traces(fig, track, 'RelSide', 'RelHeight', right))
    release_figs("🎯 リリース位置幅（日内ばらつきの平均）", "cmp_spread", draw_spread)

    st.subheader("📏 エクステンション")
    for i, (col, (name, right, track, _)) in enumerate(zip(st.columns(2), sides)):
        with col:
            st.write(f"▼ {name}")
            fig = build_extension_fig()
            pitch_traces(fig, track, 'Extension', 'RelHeight', right)
            show_chart(fig, f"cmp_ext_{i}")

    st.subheader("⚾️ 回転イメージ")
    spins = [s[3].dropna(subset=['Pitch Type', 'Spin Direction', 'Spin Rate']) for s in sides]
    types = sort_pitch_types(pd.concat(spins)['Pitch Type'].tolist())
    if not types:
        st.info("ℹ️ 回転データがありません。")
        return
    sel = st.selectbox("球種を選択:", types, key="cmp_spin_pitch")
    for col, (name, right, *_), valid in zip(st.columns(2), sides, spins):
        with col:
            st.write(f"▼ {name}")
            if (valid['Pitch Type'] == sel).any():
                render_spin_image(valid, 'Spin Direction', 'Spin Rate', 'Spin Efficiency', right, sel_type=sel, compact=True)
            else:
                st.info(f"ℹ️ {sel} の回転データがありません。")


# ==========================================
# 🏟️ 試合データ
# ==========================================
GITHUB_GAME_FILE_PATH = "data/game_data.xlsx"
OUR_TEAM = "トヨタ"
GAME_TYPES = ["OP戦", "公式戦"]
RESPONSIBLE_COLS = ['責任投手1', '責任投手2', '責任投手3', '責任投手4']
GAME_COLUMNS = ['日付', '投手名', '投手投げ手左右', '登板順', '打者名', '打者打席左右', '打者チーム', '走者状況', 'アウトカウント',
                'ボールカウント', 'ストライクカウント', '球種', '球速', '投球コース', 'ストライクゾーン', '投球結果', '初球', '結果球',
                '打球性質', '打席結果', '打球方向', '得点数', '自責点', '投球後アウトカウント', '暴投有無',
                '投球位置x座標', '投球位置y座標', '打球位置x座標', '打球位置y座標'] + RESPONSIBLE_COLS
ZONE_MIN, ZONE_MAX = 64.0, 236.0  # 投球位置座標でのストライクゾーンの端
VIEW_X, VIEW_Y = (-50, 350), (-40, 340)  # 投球位置図の表示範囲

GAME_PITCH_MAP = {"ストレート": "Fastball", "カーブ": "Curveball", "スライダー": "Slider", "スイーパー": "Sweeper", "カットボール": "Cutter",
                  "フォーク": "Splitter", "スプリット": "Splitter", "チェンジアップ": "Changeup", "ツーシーム": "2seam", "シンカー": "2seam"}

def load_game_data():
    """試合データを読み込む。未登録なら空、通信エラーなら例外(上書き消去を防ぐ)"""
    headers = {"Authorization": f"token {GITHUB_TOKEN}"}
    res = requests.get(f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_GAME_FILE_PATH}", headers=headers, timeout=15)
    if res.status_code == 404:
        return pd.DataFrame()
    if res.status_code != 200:
        raise RuntimeError(f"試合データを読み込めませんでした（{res.status_code}）")
    file_res = requests.get(res.json()["download_url"], timeout=30)
    if file_res.status_code != 200:
        raise RuntimeError(f"試合データを読み込めませんでした（{file_res.status_code}）")
    return unify_name_columns(pd.read_excel(io.BytesIO(file_res.content)), ['投手名'] + RESPONSIBLE_COLS)

def save_game_data(df, message):
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_GAME_FILE_PATH}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}"}
    res = requests.get(url, headers=headers, timeout=15)
    if res.status_code not in (200, 404):
        return False, f"GitHubに接続できませんでした（{res.status_code}）"
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
        df.to_excel(writer, index=False)
    payload = {"message": message, "content": base64.b64encode(output.getvalue()).decode("utf-8")}
    if res.status_code == 200:
        payload["sha"] = res.json().get("sha")
    put = requests.put(url, headers=headers, json=payload, timeout=60)
    if put.status_code in (200, 201):
        st.session_state['game_df'] = df
        return True, "成功"
    return False, put.json().get("message", "GitHubへの保存に失敗しました。")

def game_df():
    if 'game_df' not in st.session_state:
        try:
            st.session_state['game_df'] = load_game_data()
        except Exception as e:
            st.warning(f"⚠️ {e}")
            return pd.DataFrame()
    return st.session_state['game_df']

def game_pitchers():
    df = game_df()
    if df.empty:
        return []
    return sorted(n for n in df['投手名'].dropna().unique() if not is_hidden(n))

def clean_name(value):
    return unify_name(value)

def read_game_table(file):
    """Excel(.xlsx/.xls)とCSVの両方を読み込む。CSVはUTF-8とShift-JISに対応"""
    if not str(getattr(file, "name", file)).lower().endswith(".csv"):
        return pd.read_excel(file)
    data = file.getvalue() if hasattr(file, "getvalue") else open(file, "rb").read()
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return pd.read_csv(io.BytesIO(data), encoding=encoding, low_memory=False)
        except UnicodeDecodeError:
            continue
    raise ValueError("CSVの文字コードを判別できません。UTF-8かShift-JISで保存してください。")

def judge_decision(raw):
    """スコアの推移から勝ち投手・負け投手を判定する(公認野球規則の考え方)"""
    none = {"score": None, "win": "なし", "lose": "なし", "why": "スコアの列がないため判定できません。手で選んでください。"}
    cols = ['イニング', '表/裏', '投球後ホーム得点', '投球後ビジター得点', '得点数', '投手チーム', '投手名']
    if any(c not in raw.columns for c in cols):
        return none
    mine = raw['投手チーム'].astype(str).str.contains(OUR_TEAM)
    is_home = (raw.loc[mine, '表/裏'].astype(str) == "表").mean() > 0.5  # 表に投げる=後攻(ホーム)
    us, them = ('投球後ホーム得点', '投球後ビジター得点') if is_home else ('投球後ビジター得点', '投球後ホーム得点')

    pitchers = list(dict.fromkeys(raw.loc[mine, '投手名'].dropna().map(clean_name)))
    starter = pitchers[0]
    current, win, lose, diff, ours, theirs = starter, None, None, 0, 0, 0
    outs, allowed = {p: 0 for p in pitchers}, {p: 0 for p in pitchers}
    for i, r in raw.iterrows():
        if mine[i] and pd.notna(r['投手名']):
            current = clean_name(r['投手名'])
            gained = r.get('投球後アウトカウント', np.nan) - r.get('アウトカウント', np.nan)
            outs[current] += int(gained) if pd.notna(gained) and gained > 0 else 0
            for k in range(int(r['得点数']) if pd.notna(r['得点数']) else 0):
                owner = r.get(f'責任投手{k + 1}')
                owner = clean_name(owner) if pd.notna(owner) else current
                allowed[owner] = allowed.get(owner, 0) + 1
        new_ours = int(r[us]) if pd.notna(r[us]) else ours
        new_theirs = int(r[them]) if pd.notna(r[them]) else theirs
        new_diff = new_ours - new_theirs
        if new_diff > 0 and diff <= 0:  # 勝ち越し: その時点の投手が勝ち投手の候補
            win, lose = current, None
        elif new_diff < 0 and diff >= 0:  # 勝ち越された: 決勝点の走者の責任投手
            owner = r.get(f'責任投手{diff + 1}') if diff + 1 <= len(RESPONSIBLE_COLS) else None
            lose, win = (clean_name(owner) if pd.notna(owner) else current), None
        elif new_diff == 0:
            win = lose = None
        ours, theirs, diff = new_ours, new_theirs, new_diff

    score = (ours, theirs)
    if diff == 0:
        return {"score": score, "win": "なし", "lose": "なし", "why": "引き分けのため、勝敗はつきません。"}
    if diff < 0:
        return {"score": score, "win": "なし", "lose": lose or "なし", "why": "決勝点になった走者を出した投手（責任投手）を負け投手にしています。"}
    need = 15 if raw['イニング'].max() >= 6 else 12
    if win == starter and len(pitchers) > 1 and outs[starter] < need:
        relievers = [p for p in pitchers if p != starter]
        win = min(relievers, key=lambda p: (allowed.get(p, 0), -outs[p], pitchers.index(p)))
        why = f"先発が{need // 3}回を投げていないため、救援投手のうち失点が少なく投球回が長い投手を勝ち投手にしています。"
    else:
        why = "最後に勝ち越した時点で投げていた投手を勝ち投手にしています。"
    return {"score": score, "win": win or "なし", "lose": "なし", "why": why}

def parse_game_file(file):
    """試合の1球データ(Excel)から自チームの投手の行を取り出す"""
    raw = read_game_table(file)
    missing = [c for c in GAME_COLUMNS + ['投手チーム'] if c not in raw.columns]
    if missing:
        raise ValueError("必要な列がありません: " + "、".join(missing))
    ours = raw[raw['投手チーム'].astype(str).str.contains(OUR_TEAM)].copy()
    if ours.empty:
        raise ValueError(f"「投手チーム」が{OUR_TEAM}の行がありません。")
    opponent = str(ours['打者チーム'].dropna().mode().iloc[0])
    ours = ours[GAME_COLUMNS].copy()
    for c in ['投手名'] + RESPONSIBLE_COLS:
        ours[c] = ours[c].map(clean_name)
    ours['球種'] = ours['球種'].replace(GAME_PITCH_MAP)
    ours.loc[ours['投手名'].astype(str).str.contains("加藤") & (ours['球種'] == "Slider"), '球種'] = "Sweeper"
    ours['日付'] = pd.to_datetime(ours['日付']).dt.strftime('%Y-%m-%d')
    stadium = str(raw['球場'].dropna().iloc[0]) if '球場' in raw.columns and raw['球場'].notna().any() else ""
    return ours, opponent, stadium, judge_decision(raw)

# ---------- 成績の計算 ----------
def add_game_flags(df):
    """1球ごとの判定列を追加する"""
    d = df.copy()
    result = d['打席結果'].fillna("").astype(str)
    call = d['投球結果'].fillna("").astype(str)
    d['is_pitch'] = d['球種'].notna() | (call != "") | (result != "")
    d['PA'] = result != ""
    d['BB'] = result.str.contains("四球|敬遠|故意四")
    d['HBP'] = result.str.contains("死球")
    d['SO'] = result.str.contains("三振|振逃|振り逃げ")
    d['HR'] = result.str.contains("本")
    d['H2'] = result.str.endswith(("２", "2", "二塁打"))
    d['H3'] = result.str.endswith(("３", "3", "三塁打"))
    d['H'] = d['HR'] | d['H2'] | d['H3'] | result.str.endswith("安")
    d['AB'] = d['PA'] & ~d['BB'] & ~d['HBP'] & ~result.str.contains("犠|打撃妨害")
    d['TB'] = d['H'].astype(int) + d['H2'].astype(int) + 2 * d['H3'].astype(int) + 3 * d['HR'].astype(int)
    d['called'] = call == "見送り"
    d['whiff'] = call == "空振り"
    d['inplay'] = d['is_pitch'] & (call == "") & d['PA'] & ~d['BB'] & ~d['HBP']
    d['swing'] = d['whiff'] | (call == "ファウル") | d['inplay']
    d['strike'] = d['swing'] | d['called']
    d['in_zone'] = d['ストライクゾーン'] == 1
    d['outs'] = (d['投球後アウトカウント'] - d['アウトカウント']).clip(lower=0).fillna(0)
    return d

def charged_runs(games, name):
    """失点・自責点は「責任投手」に付ける(前の投手が出した走者の生還を含む)"""
    runs = earned = 0
    for _, r in games[(games['得点数'] > 0)].iterrows():
        owners = [r[c] for c in RESPONSIBLE_COLS if pd.notna(r[c])] or [r['投手名']] * int(r['得点数'])
        runs += owners.count(name)
        earned += owners[:int(r['自責点'] if pd.notna(r['自責点']) else 0)].count(name)
    return runs, earned

def ratio(a, b, scale=1.0):
    return a / b * scale if b else np.nan

def game_stats(games, name, mask=None):
    """games=対象試合の全行。maskを指定すると状況別(登板や失点の項目は出さない)"""
    own = games[games['投手名'] == name]
    if own.empty:
        return None
    d = add_game_flags(own)
    filtered = mask is not None
    if filtered:
        d = d[mask.reindex(own.index, fill_value=False)]
    p = d[d['is_pitch']]
    pa, ab, hits, tb = int(d['PA'].sum()), int(d['AB'].sum()), int(d['H'].sum()), int(d['TB'].sum())
    bb, hbp, so, hr = int(d['BB'].sum()), int(d['HBP'].sum()), int(d['SO'].sum()), int(d['HR'].sum())
    count = list(zip(p['ボールカウント'], p['ストライクカウント']))
    not_first = [c for c in count if c != (0, 0)]
    first = p[p['初球'] == 1]
    out_zone = p[~p['in_zone']]
    s = {"球数": len(p), "打者数": pa, "打数": ab, "被安打": hits, "被本塁打": hr, "四球": bb, "死球": hbp, "三振数": so,
         "暴投": int(d['暴投有無'].fillna(0).sum()),
         "ストライク率": ratio(p['strike'].sum(), len(p), 100),
         "有利カウント%": ratio(sum(c in [(0, 1), (1, 1), (0, 2), (1, 2), (2, 2)] for c in not_first), len(not_first), 100),
         "不利カウント%": ratio(sum(c in [(2, 0), (3, 0), (3, 1)] for c in not_first), len(not_first), 100),
         "初球ストライクゾーン投球率": ratio(first['in_zone'].sum(), len(first), 100),
         "被打率": ratio(hits, ab), "被長打率": ratio(tb, ab),
         "K%": ratio(so, pa, 100), "BB%": ratio(bb, pa, 100),
         "見逃し率": ratio(p['called'].sum(), len(p), 100), "空振り率": ratio(p['whiff'].sum(), len(p), 100),
         "CSW%": ratio(p['called'].sum() + p['whiff'].sum(), len(p), 100),
         "Whiff%": ratio(p['whiff'].sum(), p['swing'].sum(), 100),
         "BZスイング%": ratio(out_zone['swing'].sum(), len(out_zone), 100),
         "BZ空振り率": ratio(out_zone['whiff'].sum(), out_zone['swing'].sum(), 100)}
    if not filtered:
        appearances = own.groupby('GameID').agg(order=('登板順', 'min'), result=('勝敗', 'first'))
        wins, losses = int((appearances['result'] == "勝").sum()), int((appearances['result'] == "敗").sum())
        outs = int(d['outs'].sum())
        runs, earned = charged_runs(games, name)
        runners = hits + bb + hbp
        lob = ratio(runners - runs, runners - 1.4 * hr, 100) if runners - 1.4 * hr > 0 else np.nan
        s.update({"登板数": len(appearances), "先発数": int((appearances['order'] == 1).sum()),
                  "中継ぎ数": int((appearances['order'] != 1).sum()), "勝利数": wins, "勝率": ratio(wins, wins + losses),
                  "投球イニング": f"{outs // 3}.{outs % 3}", "失点": runs, "自責点": earned,
                  "防御率": ratio(earned, outs, 27), "LOB%": np.nan if pd.isna(lob) else float(np.clip(lob, 0, 100))})
    return s

def format_stat(item, value):
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return "–"
    if isinstance(value, str):
        return value
    if item in ("被打率", "被長打率", "勝率"):
        text = f"{value:.3f}"
        return text[1:] if text.startswith("0.") else text
    if item == "防御率":
        return f"{value:.2f}"
    if item.endswith("%") or item.endswith("率"):
        return f"{value:.1f}%"
    return f"{int(value)}"

# ---------- 表示 ----------
HERO_HEIGHT = 520  # 分析画面の「試合成績・能力図・写真」の縦の大きさ(ここを変えると3つとも変わる)

def render_game_panel(name):
    """能力図の左に出す試合成績"""
    games = game_df()
    stats = game_stats(games, name) if not games.empty else None
    items = ["登板数", "先発数", "中継ぎ数", "投球イニング", "球数", "打者数", "被打率", "被長打率", "防御率", "勝率"]
    rows = "".join(f'<div style="display:flex;flex:1;justify-content:space-between;align-items:center;gap:6px;white-space:nowrap;line-height:1.2;border-bottom:1px solid rgba(143,180,255,.18)">'
                   f'<span style="font-size:clamp(11px,.9vw,13px);color:#a9c4f5">{i}</span><b style="font-size:clamp(15px,1.4vw,21px)">{format_stat(i, stats.get(i)) if stats else "–"}</b></div>' for i in items)
    note = "登録した全試合の通算" if stats else "試合データがありません"
    st.markdown(f'<div style="background:#0b1730;color:#fff;border-radius:16px;padding:14px 16px;height:{HERO_HEIGHT}px;box-sizing:border-box;display:flex;flex-direction:column;overflow:hidden">'
                f'<div style="font-size:11px;color:#8fb4ff">GAME STATS</div><div style="font-weight:800;margin-bottom:4px">試合成績</div>{rows}'
                f'<div style="font-size:11px;opacity:.6;margin-top:8px">{note}</div></div>', unsafe_allow_html=True)

def situation_filters(own):
    """詳細状況選択。戻り値は(条件に合う行, 絞り込み中かどうか)"""
    with st.expander("🔎 詳細状況選択", expanded=True):
        c1, c2, c3, c4, c5 = st.columns(5)
        runner_map = {"すべて": None, "走者なし": [0], "走者あり": "any", "得点圏": "scoring", "一塁": [100], "二塁": [20], "三塁": [3],
                      "一・二塁": [120], "一・三塁": [103], "二・三塁": [23], "満塁": [123]}
        runner = c1.selectbox("走者状況", list(runner_map), key="game_f_runner")
        out = c2.selectbox("アウトカウント", ["すべて", "0アウト", "1アウト", "2アウト"], key="game_f_out")
        side = c3.selectbox("打者", ["すべて", "対右打者", "対左打者"], key="game_f_side")
        pitch = c4.selectbox("球種", ["すべて"] + sort_pitch_types(own['球種'].dropna().tolist()), key="game_f_pitch")
        course = c5.selectbox("コース", ["すべて", "ストライクゾーン", "ボールゾーン", "内角", "真ん中（内外）", "外角", "高め", "真ん中（高さ）", "低め"], key="game_f_course")

    mask = pd.Series(True, index=own.index)
    state = own['走者状況'].fillna(0).astype(int)
    if runner_map[runner] == "any":
        mask &= state != 0
    elif runner_map[runner] == "scoring":
        mask &= state.isin([20, 3, 120, 103, 23, 123])
    elif runner_map[runner] is not None:
        mask &= state.isin(runner_map[runner])
    if out != "すべて":
        mask &= own['アウトカウント'] == int(out[0])
    if side != "すべて":
        mask &= own['打者打席左右'] == side[1]
    if pitch != "すべて":
        mask &= own['球種'] == pitch
    if course != "すべて":
        x, y = own['投球位置x座標'], own['投球位置y座標']
        third = (ZONE_MAX - ZONE_MIN) / 3
        low_cut, high_cut = ZONE_MIN + third, ZONE_MAX - third
        # 座標は投手目線。右打者の内角はxが大きい側、左打者は小さい側
        inside = np.where(own['打者打席左右'] == "右", x, 2 * 150 - x)
        inside = pd.Series(inside, index=own.index)
        mask &= {"ストライクゾーン": own['ストライクゾーン'] == 1, "ボールゾーン": own['ストライクゾーン'] == 0,
                 "内角": inside > high_cut, "真ん中（内外）": inside.between(low_cut, high_cut), "外角": inside < low_cut,
                 "高め": y > high_cut, "真ん中（高さ）": y.between(low_cut, high_cut), "低め": y < low_cut}[course]
    active = any(v != "すべて" for v in (runner, out, side, pitch, course))
    return mask, active

def location_figure(pitches, catcher_view, is_right):
    """入力アプリと同じ座標系で描く(外枠 x:-50〜350 y:-40〜340 / 内枠 0〜300)"""
    fig = go.Figure()
    flip = (lambda x: 300 - x) if catcher_view else (lambda x: x)

    def shape(kind, color, width, **kw):
        fig.add_shape(type=kind, line=dict(color=color, width=width), layer="below", **kw)

    shape("rect", "#3f6fe0", 2, x0=VIEW_X[0], x1=VIEW_X[1], y0=VIEW_Y[0], y1=VIEW_Y[1])  # 外枠
    shape("rect", "#b4c8f5", 2, x0=0, x1=300, y0=0, y1=300)  # 内枠
    for left in (True, False):  # 打席の線
        m = (lambda x: x) if left else (lambda x: 300 - x)
        shape("line", "#c4c4c4", 7, x0=m(VIEW_X[0]), x1=m(68), y0=12, y1=12)
        shape("line", "#c4c4c4", 7, x0=m(36), x1=m(63), y0=VIEW_Y[0], y1=42)
    plate = ("M 63,-17 L 237,-17 L 237,-28 L 150,-40 L 63,-28 Z" if catcher_view
             else "M 63,-40 L 63,-29 L 150,-17 L 237,-29 L 237,-40 Z")
    fig.add_shape(type="path", path=plate, line=dict(width=0), fillcolor="#c4c4c4", layer="below")
    step = (ZONE_MAX - ZONE_MIN) / 3
    for i in (1, 2):
        v = ZONE_MIN + step * i
        shape("line", "#b4c8f5", 2, x0=v, x1=v, y0=ZONE_MIN, y1=ZONE_MAX)
        shape("line", "#b4c8f5", 2, x0=ZONE_MIN, x1=ZONE_MAX, y0=v, y1=v)
    shape("rect", "#2f62d9", 3, x0=ZONE_MIN, x1=ZONE_MAX, y0=ZONE_MIN, y1=ZONE_MAX)  # ストライクゾーン
    for pt in sort_pitch_types(pitches['球種'].dropna().tolist()):
        g = pitches[pitches['球種'] == pt]
        hover = [f"{pt} {'' if pd.isna(v) or v == 0 else f'{v:.0f}km/h'}<br>{b:.0f}B{s:.0f}S {o:.0f}アウト<br>{r if pd.notna(r) else c if pd.notna(c) else ''}"
                 for v, b, s, o, r, c in zip(g['球速'], g['ボールカウント'], g['ストライクカウント'], g['アウトカウント'], g['打席結果'], g['投球結果'])]
        add_glow_points(fig, flip(g['投球位置x座標']), g['投球位置y座標'], get_pitch_symbol(pt, is_right), get_pitch_color(pt), pt, size=12, hovertext=hover)
    fig.update_layout(height=600, margin=dict(l=10, r=10, t=10, b=10), paper_bgcolor="#ffffff", plot_bgcolor="#ffffff",
                      font=dict(color="#14213d"), legend=dict(orientation='h', yanchor='top', y=-0.02, xanchor='center', x=0.5))
    fig.update_xaxes(range=[VIEW_X[0] - 4, VIEW_X[1] + 4], visible=False, constrain='domain')
    fig.update_yaxes(range=[VIEW_Y[0] - 4, VIEW_Y[1] + 4], visible=False, scaleanchor="x", scaleratio=1, constrain='domain')
    return fig

def spray_figure(balls, is_right):
    """打球位置: x=一塁線方向, y=三塁線方向(本塁が原点)なので45度回して表示"""
    fig = go.Figure()
    rot = lambda x, y: ((x - y) / np.sqrt(2), (x + y) / np.sqrt(2))
    angle = np.linspace(0, np.pi / 2, 60)
    radius = 270 + 60 * np.sin(2 * angle)  # 両翼270 中堅330
    fx, fy = rot(radius * np.cos(angle), radius * np.sin(angle))

    def area(xs, ys, fill, line="white"):
        fig.add_trace(go.Scatter(x=xs, y=ys, mode='lines', fill='toself', fillcolor=fill, line=dict(color=line, width=2),
                                 showlegend=False, hoverinfo='skip'))

    area(np.r_[0, fx, 0], np.r_[0, fy, 0], "#4e9a51")
    dirt = np.linspace(0, np.pi / 2, 40)
    area(*[np.r_[0, v, 0] for v in rot(135 * np.cos(dirt), 135 * np.sin(dirt))], "#c8955f")
    area(*rot(np.array([8, 80, 80, 8, 8]), np.array([8, 8, 80, 80, 8])), "#5fae60")
    for bx, by in ((80, 0), (80, 80), (0, 80), (0, 0)):
        px_, py_ = rot(bx, by)
        fig.add_trace(go.Scatter(x=[px_], y=[py_], mode='markers', marker=dict(size=11, symbol='diamond', color='white'), showlegend=False, hoverinfo='skip'))

    hits = add_game_flags(balls)['H'] if not balls.empty else pd.Series(dtype=bool)
    for pt in sort_pitch_types(balls['球種'].dropna().tolist()):
        g = balls[balls['球種'] == pt]
        xs, ys = rot(g['打球位置x座標'].astype(float), g['打球位置y座標'].astype(float))
        symbol = get_pitch_symbol(pt, is_right)
        is_hit = hits.loc[g.index]
        fig.add_trace(go.Scatter(
            x=xs, y=ys, mode='markers', name=pt,
            hovertext=[f"{pt}<br>{r}<br>{k if pd.notna(k) else ''}" for r, k in zip(g['打席結果'], g['打球性質'])], hoverinfo='text',
            marker=dict(size=[18 if h else 13 for h in is_hit], symbol=symbol, color=get_pitch_color(pt),
                        line=dict(width=[3 if h else 1 for h in is_hit], color=['#ffffff' if h else '#14213d' for h in is_hit]))))
    fig.update_layout(height=600, margin=dict(l=10, r=10, t=10, b=10), paper_bgcolor=SKY_COLOR, plot_bgcolor=SKY_COLOR,
                      legend=dict(orientation='h', yanchor='top', y=-0.02, xanchor='center', x=0.5))
    fig.update_xaxes(range=[-240, 240], visible=False, constrain='domain')
    fig.update_yaxes(range=[-55, 345], visible=False, scaleanchor="x", scaleratio=1, constrain='domain')
    return fig

def render_stats_tables(columns):
    """columns = {列名: 成績dict}"""
    groups = [("登板・結果", ["登板数", "先発数", "中継ぎ数", "勝利数", "勝率", "投球イニング", "失点", "自責点", "防御率", "LOB%", "暴投"]),
              ("打者との対戦", ["球数", "打者数", "打数", "被安打", "被本塁打", "四球", "死球", "三振数", "被打率", "K%", "BB%"]),
              ("投球内容", ["ストライク率", "有利カウント%", "不利カウント%", "初球ストライクゾーン投球率", "見逃し率", "空振り率", "CSW%", "Whiff%", "BZスイング%", "BZ空振り率"])]
    for col, (title, items) in zip(st.columns(3), groups):
        head = f"<th>{title}</th>" + "".join(f"<th>{c}</th>" for c in columns)
        body = "".join("<tr><td style='text-align:left;font-weight:700'>" + item + "</td>"
                       + "".join(f"<td>{format_stat(item, s.get(item)) if s else '–'}</td>" for s in columns.values()) + "</tr>" for item in items)
        col.markdown(f'<div class="tbl-wrap"><table class="stat"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>', unsafe_allow_html=True)

def render_game_detail(name):
    """試合詳細成績タブ"""
    games = game_df()
    if games.empty or name not in set(games['投手名']):
        st.info("ℹ️ この投手の試合データは、まだ登録されていません。")
        return
    games = games.reset_index(drop=True)
    c1, c2 = st.columns(2)
    game_type = c1.radio("試合種別", ["すべて"] + GAME_TYPES, horizontal=True, key="game_f_type")
    catcher_view = c2.radio("投球位置の視点", ["投手目線", "捕手目線"], horizontal=True, key="game_f_view") == "捕手目線"

    own = games[games['投手名'] == name]
    mask, active = situation_filters(own)
    selected = own if game_type == "すべて" else own[own['試合種別'] == game_type]
    shown = games.loc[selected.index][mask.loc[selected.index]]
    is_right = PLAYER_HANDS.get(name, "右") == "右"

    left, right = st.columns(2)
    with left:
        st.write("▼ 投球位置（形＝球種）")
        located = shown.dropna(subset=['球種', '投球位置x座標', '投球位置y座標'])
        show_chart(location_figure(located, catcher_view, is_right), "game_location")
    with right:
        st.write("▼ 結果球の打球方向（大きい白縁＝安打）")
        balls = shown[shown['打席結果'].notna()].dropna(subset=['球種', '打球位置x座標', '打球位置y座標'])
        show_chart(spray_figure(balls, is_right), "game_spray")

    st.subheader("📋 試合成績詳細表")
    columns = {}
    for label, kind in (("OP戦", "OP戦"), ("公式戦", "公式戦"), ("合計", None)):
        if game_type != "すべて" and label != game_type:
            continue
        subset = games if kind is None else games[games['試合種別'] == kind]
        columns[label] = game_stats(subset, name, mask=mask if active else None)
    render_stats_tables(columns)
    if active:
        st.caption("詳細状況で絞り込んでいる間は、登板数・勝敗・イニング・失点・防御率・LOB%は「–」になります（状況ごとに分けられないため）。")
    with st.expander("計算方法"):
        st.markdown("""
- 防御率は9回換算。失点・自責点は「責任投手」に付けます。勝率＝勝利÷(勝利＋敗戦)
- ストライク率＝(見逃し・空振り・ファウル・打球)÷球数
- 有利／不利カウント%の分母は、初球(0B0S)を除く全投球
- 空振り率・見逃し率・CSW%の分母は球数、Whiff%の分母はスイング数
- BZスイング%＝ボールゾーンのスイング÷ボールゾーンの球数、BZ空振り率＝ボールゾーンの空振り÷ボールゾーンのスイング
- K%・BB%の分母は打者数（BBに死球は含みません）。LOB%＝(安打＋四球＋死球−失点)÷(安打＋四球＋死球−1.4×本塁打)
""")

def register_games(files, n):
    """選んだ試合ファイルを確認して、まとめて登録する"""
    try:
        current = load_game_data()
    except Exception as e:
        st.error(f"❌ {e}")
        return
    registered = set() if current.empty else set(current['GameID'])

    parsed, seen = [], set()
    for file in files:
        digest = hashlib.md5(file.getvalue()).hexdigest()[:10]
        if digest in seen:
            st.warning(f"⚠️ {file.name} は同じ内容のファイルがあるため、1回だけ登録します。")
            continue
        seen.add(digest)
        try:
            parsed.append((file.name, digest, parse_game_file(file)))
        except Exception as e:
            st.error(f"❌ {file.name} を読み込めません: {e}")
    if not parsed:
        return
    parsed.sort(key=lambda x: (x[2][0]['日付'].iloc[0], x[0]))

    games, counts = [], {}
    for filename, key, (rows, opponent, stadium, decision) in parsed:
        date_str = rows['日付'].iloc[0]
        pitchers = list(dict.fromkeys(rows['投手名'].dropna()))
        default_no = counts[(date_str, opponent)] = counts.get((date_str, opponent), 0) + 1
        score = decision["score"]
        score_text = f"{score[0]} - {score[1]}（{'勝ち' if score[0] > score[1] else '負け' if score[0] < score[1] else '引き分け'}）" if score else "不明"
        with st.container(border=True):
            st.markdown(f"**📅 {date_str} ｜ {OUR_TEAM} {score_text} ｜ 対戦相手：{opponent}**")
            st.caption(filename)
            c1, c2, c3, c4 = st.columns(4)
            game_type = c1.radio("試合種別", GAME_TYPES, index=1 if "公式" in stadium else 0, horizontal=True, key=f"game_type_{n}_{key}")
            number = c2.number_input("この日の第何試合", min_value=1, max_value=9, value=default_no, key=f"game_no_{n}_{key}_{default_no}")
            options = ["なし"] + pitchers
            winner = c3.selectbox("勝ち投手（自動判定）", options, index=options.index(decision["win"]) if decision["win"] in options else 0,
                                  key=f"game_win_{n}_{key}")
            loser = c4.selectbox("負け投手（自動判定）", options, index=options.index(decision["lose"]) if decision["lose"] in options else 0,
                                 key=f"game_lose_{n}_{key}")
            st.caption(f"判定理由：{decision['why']} 違う場合は上の欄で選び直せます。")
            preview = []
            tmp = rows.assign(GameID="preview", 勝敗="")
            for p in pitchers:
                stats = game_stats(tmp, p)
                mark = "勝" if p == winner else "負" if p == loser else ""
                preview.append({"投手": p, "勝敗": mark, "投球回": stats["投球イニング"], "球数": stats["球数"],
                                "打者": stats["打者数"], "失点": stats["失点"], "自責点": stats["自責点"]})
            st.dataframe(pd.DataFrame(preview), use_container_width=True, hide_index=True)
        games.append({"id": f"{date_str}|{opponent}|{int(number)}", "rows": rows, "type": game_type, "opponent": opponent,
                      "date": date_str, "score": score_text, "win": winner, "lose": loser})

    st.markdown("#### ✅ 登録内容の確認")
    st.dataframe(pd.DataFrame([{"日付": g["date"], "相手": g["opponent"], "試合種別": g["type"], "スコア": g["score"],
                                "勝ち投手": g["win"], "負け投手": g["lose"],
                                "登録": "上書き" if g["id"] in registered else "新規"} for g in games]),
                 use_container_width=True, hide_index=True)
    ids = [g["id"] for g in games]
    problems = []
    if len(ids) != len(set(ids)):
        problems.append("同じ日・同じ相手の試合が重なっています。「この日の第何試合」を変えてください。")
    problems += [f"{g['date']} の勝ち投手と負け投手が同じです。" for g in games if g["win"] != "なし" and g["win"] == g["lose"]]
    for p in problems:
        st.error(p)
    if st.button(f"🚀 {len(games)}試合を登録する", type="primary", use_container_width=True, key=f"game_save_{n}", disabled=bool(problems)):
        added = [g["rows"].assign(GameID=g["id"], 試合種別=g["type"], 対戦相手=g["opponent"],
                                  勝敗=np.where(g["rows"]['投手名'] == g["win"], "勝", np.where(g["rows"]['投手名'] == g["lose"], "敗", "")))
                 for g in games]
        kept = current if current.empty else current[~current['GameID'].isin(ids)]
        with st.spinner("GitHubに保存しています..."):
            ok, msg = save_game_data(pd.concat([kept] + added, ignore_index=True), f"Add {len(games)} game(s)")
        if ok:
            st.session_state["game_upload_no"] = n + 1
            st.session_state["game_message"] = f"🎉 {len(games)}試合を登録しました。"
            st.rerun()
        else:
            st.error(f"❌ {msg}")

def render_game_admin():
    """管理者: 試合データの登録・削除"""
    st.subheader("🏟️ 試合データの登録")
    if st.session_state.get("game_message"):
        st.success(st.session_state.pop("game_message"))
    n = st.session_state.get("game_upload_no", 0)
    files = st.file_uploader("試合の1球データ（Excel・CSV）を選択（複数選択できます）", type=['xlsx', 'xls', 'csv'],
                             accept_multiple_files=True, key=f"game_file_{n}")
    if files:
        register_games(files, n)

    st.divider()
    st.subheader("🗑️ 登録済みの試合を削除")
    try:
        current = load_game_data()
    except Exception as e:
        st.error(f"❌ {e}")
        return
    if current.empty:
        st.caption("登録されている試合はありません。")
        return
    info = current.drop_duplicates('GameID').sort_values('日付')
    labels = {r['GameID']: f"{r['日付']} {r['対戦相手']}戦（{r['試合種別']}／第{r['GameID'].split('|')[-1]}試合）" for _, r in info.iterrows()}
    target = st.selectbox("削除する試合", list(labels), format_func=labels.get, key="game_del")
    sure = st.checkbox("この試合を削除することを確認しました", key="game_del_ok")
    if st.button("🚨 この試合を削除する", disabled=not sure, key="game_del_btn"):
        ok, msg = save_game_data(current[current['GameID'] != target], "Delete game data")
        if ok:
            st.session_state["game_message"] = "削除しました。"
            st.rerun()
        else:
            st.error(f"❌ {msg}")

def render_tracking_analysis(p_name):
    
    df_all = visible_df()
    df_all = standardize_pitch_types(df_all)
    df_all = ensure_batter_side_column(df_all)
    
    if df_all.empty:
        render_game_panel(p_name)
        st.info("データが未登録か、GitHubからロードできませんでした。「投手データ登録・削除」タブからアップロードしてください。")
    else:
        if 'Data Source' not in df_all.columns:
            df_all['Data Source'] = "Trackman（トラックマン）"
        else:
            df_all['Data Source'] = df_all['Data Source'].fillna("Trackman（トラックマン）")
            
        hero = st.container()  # 能力図と写真(期間などの絞り込み後に中身を入れる)
        st.caption("選手は左上の ☰ メニューから切り替えられます。")
        sel_c2, sel_c3, sel_c4 = st.columns(3)
        
        df_player = df_all[df_all['Player Name'] == p_name].copy()
        
        # 加藤選手の場合、Slider系をSweeperに完全統一
        if "加藤" in str(p_name):
            for col in ['Pitch Type', 'TaggedPitchType']:
                if col in df_player.columns:
                    df_player[col] = df_player[col].replace({
                        'Slider': 'Sweeper', 'slider': 'Sweeper', 
                        'SL': 'Sweeper', 'sl': 'Sweeper', 
                        'スライダー': 'Sweeper'
                    })

        df_player['Date'] = pd.to_datetime(df_player['Date']).dt.date
        
        today = date.today()
        current_year = today.year
        
        available_dates = sorted(df_player['Date'].unique())
        if available_dates:
            target_year = available_dates[-1].year
            min_data_date = available_dates[0]
            max_data_date = available_dates[-1]
        else:
            target_year = current_year
            min_data_date = today
            max_data_date = today
            
        period_options = ["全体", "今日", "今週", "今月"]
        for m in range(1, 12 + 1):
            period_options.append(f"{m}月")
        period_options.append("カスタム")
        
        with sel_c2:
            selected_period = st.selectbox("分析対象の期間", period_options, index=0, key="pitch_period_select")
        
        start_date, end_date = None, None
        
        if selected_period == "全体":
            start_date, end_date = min_data_date, max_data_date
        elif selected_period == "今日":
            start_date, end_date = today, today
        elif selected_period == "今週":
            start_date = today - timedelta(days=6)
            end_date = today
        elif selected_period == "今月":
            start_date = today.replace(day=1)
            next_month = today.replace(day=28) + timedelta(days=4)
            end_date = next_month.replace(day=1) - timedelta(days=1)
        elif "月" in selected_period:
            try:
                m_num = int(selected_period.replace("月", ""))
                start_date = date(target_year, m_num, 1)
                if m_num == 12:
                    end_date = date(target_year, 12, 31)
                else:
                    end_date = date(target_year, m_num + 1, 1) - timedelta(days=1)
            except Exception as e:
                start_date, end_date = min_data_date, max_data_date
        elif selected_period == "カスタム":
            with st.container():
                custom_range = st.date_input("細かく日程を指定", value=(min_data_date, max_data_date), min_value=min_data_date, max_value=max_data_date, key="pitch_view_d")
                if isinstance(custom_range, tuple) and len(custom_range) == 2:
                    start_date, end_date = custom_range
                elif isinstance(custom_range, date):
                    start_date, end_date = custom_range, custom_range
                    
        with sel_c3:
            view_type = st.selectbox("練習種別フィルター", ["両方（すべて表示）", "ブルペンのみ", "シートBTのみ"], key="pitch_view_type")
        with sel_c4:
            source_filter = st.selectbox("データ元フィルター", ["両方（すべて表示）", "Trackmanのみ", "Rapsodoのみ"], key="pitch_view_source")
        
        if start_date and end_date:
            df_base = df_player[(df_player['Date'] >= start_date) & (df_player['Date'] <= end_date)].copy()
            
            if view_type == "ブルペンのみ":
                df_base = df_base[df_base['Data Type'] == "ブルペン"]
            elif view_type == "シートBTのみ":
                df_base = df_base[df_base['Data Type'] == "シートBT"]
        else:
            df_base = pd.DataFrame()

        # 機器を1つ選んだ場合は、すべての項目をその機器のデータにする
        single_device = source_filter != "両方（すべて表示）"
        if single_device and not df_base.empty:
            device_key = "Trackman" if source_filter == "Trackmanのみ" else "Rapsodo"
            df_base = df_base[df_base['Data Source'].astype(str).str.contains(device_key)]
        pos_label = source_filter.replace("のみ", "") if single_device else "Trackman"
        spin_label = source_filter.replace("のみ", "") if single_device else "Rapsodo"
            
        if df_base.empty:
            with hero:
                game_col, photo_col = st.columns([1, 2])
                with game_col:
                    render_game_panel(p_name)
                with photo_col:
                    show_photo(p_name, height=HERO_HEIGHT)
            st.info("ℹ️ この条件に該当するデータがありません。")
        else:
            df_base = standardize_pitch_types(df_base)
            df_base = ensure_batter_side_column(df_base)
            
            # 再度念のため加藤選手の場合の置換を確実に適用
            if "加藤" in str(p_name):
                for col in ['Pitch Type', 'TaggedPitchType']:
                    if col in df_base.columns:
                        df_base[col] = df_base[col].replace({
                            'Slider': 'Sweeper', 'slider': 'Sweeper', 
                            'SL': 'Sweeper', 'sl': 'Sweeper', 
                            'スライダー': 'Sweeper'
                        })

            df_base['ID'] = df_base.index
            cols_to_num = ['Spin Rate', 'Spin Efficiency', 'VB', 'HB', 'Velocity', 'RelHeight', 'RelSide', 'Extension', 'VertRelAngle']
            for c in cols_to_num:
                if c in df_base.columns:
                    df_base[c] = pd.to_numeric(df_base[c].astype(str).str.replace('%', ''), errors='coerce')
            hand = PLAYER_HANDS.get(p_name, "右")
            is_right_hand = (hand == "右")
            
            # 各種データフレームに球種シンボルを追加
            df_base = add_symbol_column(df_base, is_right_hand)
            
            c_dir, c_rev, c_eff, c_vb, c_hb, c_vel, c_rh, c_rs, c_ext = 'Spin Direction', 'Spin Rate', 'Spin Efficiency', 'VB', 'HB', 'Velocity', 'RelHeight', 'RelSide', 'Extension'
            c_vra = 'VertRelAngle'
            
            # --- 変化量・リリース用データ (常にトラックマンデータのみに固定) ---
            df_pos_source = df_base.copy() if single_device else trackman_only(df_base)
            df_pos_source = standardize_pitch_types(df_pos_source)
            df_pos_source = ensure_batter_side_column(df_pos_source)
            if "加藤" in str(p_name):
                for col in ['Pitch Type', 'TaggedPitchType']:
                    if col in df_pos_source.columns:
                        df_pos_source[col] = df_pos_source[col].replace({
                            'Slider': 'Sweeper', 'slider': 'Sweeper', 
                            'SL': 'Sweeper', 'sl': 'Sweeper', 
                            'スライダー': 'Sweeper'
                        })
            df_pos_source = add_symbol_column(df_pos_source, is_right_hand)
            df_pos_source['Pitch_No'] = df_pos_source.groupby('Date').cumcount() + 1
            
            with hero:
                game_col, radar_col, photo_col = st.columns([1.3, 3, 1.9])
                with game_col:
                    render_game_panel(p_name)
                with radar_col:
                    # チーム平均も同じ期間・練習種別・機器で計算
                    team_df = prepare_data(df_all)
                    team_dates = pd.to_datetime(team_df['Date']).dt.date
                    team_df = team_df[(team_dates >= start_date) & (team_dates <= end_date)]
                    if view_type != "両方（すべて表示）":
                        team_df = team_df[team_df['Data Type'] == view_type.replace("のみ", "")]
                    base, pos, spin = split_sources(prepare_data(df_base), source_filter)
                    render_ability_chart(base, pos, spin, "ability_radar", team=team_scores(team_df, source_filter), height=HERO_HEIGHT)
                with photo_col:
                    show_photo(p_name, height=HERO_HEIGHT)

            # --- 共通の月ごとのカラーマップ定義（全グラフで統一） ---
            if 'Date' in df_pos_source.columns and not df_pos_source['Date'].dropna().empty:
                all_months = sorted(df_pos_source['Date'].apply(lambda d: pd.to_datetime(d).strftime('%Y-%m')).unique().tolist())
            else:
                all_months = []
            
            color_palette = px.colors.qualitative.Plotly
            month_color_map = {m: color_palette[i % len(color_palette)] for i, m in enumerate(all_months)}

            # --- 回転系・3D用データ (df_rot_source) ---
            df_rot_source = df_base.copy() if single_device else spin_source(df_base)
            df_rot_source = standardize_pitch_types(df_rot_source)
            if "加藤" in str(p_name):
                for col in ['Pitch Type', 'TaggedPitchType']:
                    if col in df_rot_source.columns:
                        df_rot_source[col] = df_rot_source[col].replace({
                            'Slider': 'Sweeper', 'slider': 'Sweeper', 
                            'SL': 'Sweeper', 'sl': 'Sweeper', 
                            'スライダー': 'Sweeper'
                        })
            df_rot_source = add_symbol_column(df_rot_source, is_right_hand)
            
            # チーム平均算出（位置系はTrackman基準のチーム平均）
            df_team_calc = df_all.copy()
            df_team_calc = standardize_pitch_types(df_team_calc)
            for c in [c_rh, c_rs]:
                if c in df_team_calc.columns:
                    df_team_calc[c] = pd.to_numeric(df_team_calc[c].astype(str).str.replace('%', ''), errors='coerce')
            
            df_team_calc = df_team_calc[
                df_team_calc['Data Source'].astype(str).str.contains(pos_label) & 
                (~df_team_calc['Player Name'].astype(str).str.contains("ヴァデルナ"))
            ].dropna(subset=[c_rh, c_rs])
            
            if not df_team_calc.empty:
                df_team_calc['RelSide_abs'] = df_team_calc[c_rs].abs()
                player_means = df_team_calc.groupby('Player Name').agg({
                    c_rh: 'mean',
                    'RelSide_abs': 'mean'
                }).reset_index()
                
                team_avg_rh = float(player_means[c_rh].mean())
                team_abs_rs = float(player_means['RelSide_abs'].mean())
                team_display_rs = float(team_abs_rs if is_right_hand else -team_abs_rs)
            else:
                team_avg_rh, team_display_rs = None, None
                
            if 'Pitch Type' in df_base.columns:
                st.subheader(f"📊 平均データサマリー ({start_date} ～ {end_date} / {view_type} / {source_filter})")
                
                def summarize(frame, columns):
                    agg = {c: ['mean', 'max'] if c == c_vel else 'mean' for c in columns if c in frame.columns}
                    if not agg or frame.empty:
                        return pd.DataFrame()
                    out = frame.groupby('Pitch Type').agg(agg)
                    out.columns = [f"{a}_{b}" for a, b in out.columns] if isinstance(out.columns, pd.MultiIndex) else [f"{a}_mean" for a in out.columns]
                    return out

                # 球速=表示中の全データ / 回転=回転用の機器 / 変化量・位置・角度=位置用の機器
                stats_df = summarize(df_base, [c_vel])
                for part in (summarize(df_rot_source, [c_rev, c_eff]),
                             summarize(df_pos_source, [c_vb, c_hb, c_rh, c_rs, c_ext, c_vra])):
                    if not part.empty:
                        stats_df = part if stats_df.empty else stats_df.join(part, how='outer')
                stats_df = stats_df.rename_axis('Pitch Type').reset_index()
                
                rename_dict = {
                    f"{c_vel}_mean": "平均球速", f"{c_vel}_max": "最高球速",
                    f"{c_rev}_mean": "平均回転数", f"{c_eff}_mean": "回転効率 (%)",
                    f"{c_vb}_mean": "縦変化量 (VB)", f"{c_hb}_mean": "横変化量 (HB)",
                    f"{c_rh}_mean": "リリース高さ (m)", f"{c_rs}_mean": "リリース横位置 (m)",
                    f"{c_ext}_mean": "エクステンション (m)",
                    f"{c_vra}_mean": "縦リリース角度 (°)"
                }
                stats_df = stats_df.rename(columns=rename_dict)
                
                stats_df['sort_rank'] = stats_df['Pitch Type'].apply(get_pitch_rank)
                stats_df = stats_df.sort_values(by=['sort_rank', 'Pitch Type']).drop(columns=['sort_rank']).reset_index(drop=True)
                
                if "平均球速" in stats_df.columns:
                    fastball = stats_df.loc[stats_df['Pitch Type'] == 'Fastball', "平均球速"]
                    base = float(fastball.iloc[0]) if not fastball.empty else np.nan
                    stats_df.insert(stats_df.columns.get_loc("平均球速") + 1, "ストレート比 (%)", stats_df["平均球速"] / base * 100)
                render_summary_table(stats_df)
                
                if not single_device:
                    st.caption("球速は両機器、回転はRapsodo（なければTrackman）、変化量・リリース・角度はTrackmanのデータです。")
                
                active_pitch_types = sort_pitch_types(df_pos_source['Pitch Type'].dropna().unique().tolist()) if not df_pos_source.empty else []
                category_orders_dict = {"Pitch Type": active_pitch_types}
                symbol_map_dict = {s: s for s in df_pos_source['Symbol'].unique()} if 'Symbol' in df_pos_source.columns else {}
                
                # --- 📈 変化量マップ（Trackman基準・限定） ---
                st.divider()
                st.subheader(f"📈 変化量マップ（{pos_label}基準）")

                st.caption("各図の下の凡例を押すと、球種や月の表示・非表示を切り替えられます。")
                mov_df = df_pos_source.dropna(subset=['Pitch Type', c_hb, c_vb]) if {c_hb, c_vb} <= set(df_pos_source.columns) else pd.DataFrame()

                if mov_df.empty:
                    st.info(f"ℹ️ この条件に該当する変化量データ（{pos_label}）がありません。")
                else:
                    mov_pts = sort_pitch_types(mov_df['Pitch Type'].unique().tolist())
                    plot_col1, plot_col2, plot_col3 = st.columns(3)

                    with plot_col1:
                        st.write("▼ 全投球プロット")
                        fig_all = go.Figure()
                        add_movement_backdrop(fig_all)
                        for pt in mov_pts:
                            grp = mov_df[mov_df['Pitch Type'] == pt]
                            color = get_pitch_color(pt)
                            if len(grp) >= 3:  # 球種ごとのまとまりを楕円で表示
                                add_ellipse(fig_all, grp[c_hb].mean(), grp[c_vb].mean(), 1.5 * grp[c_hb].std(), 1.5 * grp[c_vb].std(), color, pt, 0.14)
                            vel = grp[c_vel] if c_vel in grp.columns else [np.nan] * len(grp)
                            hover = [f"{pt}<br>{d} {t}<br>球速 {v:.1f}km/h<br>HB {h:.1f} / VB {b:.1f}cm"
                                     for d, t, v, h, b in zip(grp['Date'], grp['Data Type'], vel, grp[c_hb], grp[c_vb])]
                            add_glow_points(fig_all, grp[c_hb], grp[c_vb], get_pitch_symbol(pt, is_right_hand), color, pt, size=9, hovertext=hover)
                        style_movement_fig(fig_all)
                        show_chart(fig_all, "chart_hb_vb_all")

                    with plot_col2:
                        st.write("▼ 球種別平均プロット")
                        fig_avg = go.Figure()
                        add_movement_backdrop(fig_avg)
                        means = mov_df.groupby('Pitch Type')[[c_hb, c_vb]].mean()
                        add_average_points(fig_avg, means, c_hb, c_vb, mov_pts, is_right_hand)
                        style_movement_fig(fig_avg)
                        show_chart(fig_avg, linked=True)

                    with plot_col3:
                        st.write("▼ 月別平均（色＝月 / 形＝球種）")
                        df_month_vb = mov_df.dropna(subset=['Date']).copy()
                        if not df_month_vb.empty:
                            df_month_vb['Month'] = pd.to_datetime(df_month_vb['Date']).dt.strftime('%Y-%m')
                            fig_month_vb = go.Figure()
                            add_movement_backdrop(fig_month_vb)
                            add_month_points(fig_month_vb, df_month_vb, c_hb, c_vb, month_color_map, is_right_hand, "HB", "VB", "cm", 1)
                            style_movement_fig(fig_month_vb)
                            show_chart(fig_month_vb, linked=True)
                        else:
                            st.info("ℹ️ 月別に表示できるデータがありません。")

                # --- 📍 リリース位置プロット（Trackman基準・限定） ---
                st.divider()
                st.subheader(f"📍 リリース位置（投手目線 / {hand}投手・{pos_label}データ）")
                
                if view_type == "シートBTのみ":
                    df_rhb = df_pos_source[df_pos_source['BatterSide'] == "対右打者"].copy()
                    df_lhb = df_pos_source[df_pos_source['BatterSide'] == "対左打者"].copy()
                    df_unknown_side = df_pos_source[df_pos_source['BatterSide'] == "未記録"].copy()

                    st.markdown("#### 🆚 対右打者")
                    render_release_section_block(
                        df_rhb, c_rh, c_rs, c_vel, hand, is_right_hand,
                        symbol_map_dict, category_orders_dict, month_color_map,
                        team_display_rs, team_avg_rh, key_prefix="sheet_rhb"
                    )

                    st.markdown("---")
                    st.markdown("#### 🆚 対左打者")
                    render_release_section_block(
                        df_lhb, c_rh, c_rs, c_vel, hand, is_right_hand,
                        symbol_map_dict, category_orders_dict, month_color_map,
                        team_display_rs, team_avg_rh, key_prefix="sheet_lhb"
                    )

                    if not df_unknown_side.empty:
                        st.markdown("---")
                        st.markdown("#### ❓ 打席未記録データ")
                        render_release_section_block(
                            df_unknown_side, c_rh, c_rs, c_vel, hand, is_right_hand,
                            symbol_map_dict, category_orders_dict, month_color_map,
                            team_display_rs, team_avg_rh, key_prefix="sheet_unk"
                        )
                else:
                    render_release_section_block(
                        df_pos_source, c_rh, c_rs, c_vel, hand, is_right_hand,
                        symbol_map_dict, category_orders_dict, month_color_map,
                        team_display_rs, team_avg_rh, key_prefix="chart"
                    )
                    
                # --- 📐 縦リリース角度（VertRelAngle）分析セクション ---
                st.divider()
                st.subheader("📐 縦リリース角度分析 (Vertical Release Angle)")
                
                df_vra_source = df_pos_source.copy()
                
                if c_vra in df_vra_source.columns and not df_vra_source[c_vra].dropna().empty:
                    ang_col1, ang_col2 = st.columns(2)
                    
                    with ang_col1:
                        st.write("▼ 球種ごとの全投球 縦リリース角度 [°]（横線＝平均）")
                        vra_df = df_vra_source.dropna(subset=[c_vra, 'Pitch Type'])
                        vra_pts = sort_pitch_types(vra_df['Pitch Type'].unique().tolist())
                        fig_vra_all = go.Figure()
                        for idx_pt, pt in enumerate(vra_pts):
                            grp = vra_df[vra_df['Pitch Type'] == pt]
                            color = get_pitch_color(pt)
                            # 点が重ならないように横に少しずらして並べる
                            jitter = np.linspace(-0.3, 0.3, len(grp)) if len(grp) > 1 else np.array([0.0])
                            hover = [f"{pt}<br>{d} {t}<br>{v:.2f}°" for d, t, v in zip(grp['Date'], grp['Data Type'], grp[c_vra])]
                            add_glow_points(fig_vra_all, idx_pt + jitter, grp[c_vra], get_pitch_symbol(pt, is_right_hand), color, pt, size=8, hovertext=hover)
                            mean_v = float(grp[c_vra].mean())
                            fig_vra_all.add_trace(go.Scatter(x=[idx_pt - 0.38, idx_pt + 0.38], y=[mean_v, mean_v], mode='lines', legendgroup=pt,
                                                             showlegend=False, hoverinfo='skip', line=dict(color=color, width=4)))
                        fig_vra_all.add_hline(y=0, line_dash="dash", line_color="gray")
                        fig_vra_all.update_layout(
                            plot_bgcolor='white', height=420, legend=dict(orientation='h', yanchor='top', y=-0.2, xanchor='center', x=0.5),
                            xaxis=dict(title='球種', tickmode='array', tickvals=list(range(len(vra_pts))), ticktext=[str(p) for p in vra_pts], showgrid=False, zeroline=False),
                            yaxis=dict(title='縦リリース角度 [°]', gridcolor='lightgray')
                        )
                        show_chart(fig_vra_all, "chart_vert_rel_angle_all")
                            
                    with ang_col2:
                        st.write("▼ 球種別平均 縦リリース角度 [°]")
                        vra_avg_df = df_vra_source.dropna(subset=[c_vra]).groupby('Pitch Type').agg({c_vra: 'mean'}).reset_index()
                        
                        fig_vra_avg = go.Figure()
                        for pt in sort_pitch_types(vra_avg_df['Pitch Type'].tolist()):
                            value = float(vra_avg_df.loc[vra_avg_df['Pitch Type'] == pt, c_vra].iloc[0])
                            fig_vra_avg.add_trace(go.Bar(x=[pt], y=[value], name=pt, marker_color=get_pitch_color(pt),
                                                         text=[f"<b>{value:.2f}</b>"], textposition='outside',
                                                         textfont=dict(color='#000000', size=14), cliponaxis=False))
                        low, high = min(0.0, vra_avg_df[c_vra].min()), max(0.0, vra_avg_df[c_vra].max())
                        pad = max((high - low) * 0.18, 0.2)
                        fig_vra_avg.add_hline(y=0, line_dash="dash", line_color="gray")
                        fig_vra_avg.update_layout(
                            plot_bgcolor='white', height=420,
                            legend=dict(orientation='h', yanchor='top', y=-0.2, xanchor='center', x=0.5),
                            xaxis=dict(title='球種', gridcolor='lightgray'),
                            yaxis=dict(title='平均 縦リリース角度 [°]', gridcolor='lightgray', range=[low - pad, high + pad])
                        )
                        show_chart(fig_vra_avg, "chart_vert_rel_angle_avg")

                    # シートBTのみ選択時の投球位置5段階別（縦リリース角度＆変化量）表示
                    if view_type == "シートBTのみ":
                        render_sheet_5zone_vra_movement_section(
                            df_vra_source, c_vra, c_vb, c_hb, c_vel, is_right_hand, category_orders_dict
                        )
                else:
                    st.info("ℹ️ 縦リリース角度（VertRelAngle）データが含まれていません。")
                    
                # --- 📏 エクステンション分析セクション ---
                st.divider()
                st.subheader("📏 エクステンション分析（プレートからの距離 ＆ リリース高さ）")
                
                if view_type == "シートBTのみ":
                    df_rhb_ext = df_pos_source[df_pos_source['BatterSide'] == "対右打者"].copy()
                    df_lhb_ext = df_pos_source[df_pos_source['BatterSide'] == "対左打者"].copy()
                    df_unk_ext = df_pos_source[df_pos_source['BatterSide'] == "未記録"].copy()

                    st.markdown("#### 🆚 対右打者")
                    render_extension_section_block(
                        df_rhb_ext, c_ext, c_rh, c_vel, is_right_hand,
                        symbol_map_dict, category_orders_dict, month_color_map, key_prefix="sheet_rhb"
                    )

                    st.markdown("---")
                    st.markdown("#### 🆚 対左打者")
                    render_extension_section_block(
                        df_lhb_ext, c_ext, c_rh, c_vel, is_right_hand,
                        symbol_map_dict, category_orders_dict, month_color_map, key_prefix="sheet_lhb"
                    )

                    if not df_unk_ext.empty:
                        st.markdown("---")
                        st.markdown("#### ❓ 打席未記録データ")
                        render_extension_section_block(
                            df_unk_ext, c_ext, c_rh, c_vel, is_right_hand,
                            symbol_map_dict, category_orders_dict, month_color_map, key_prefix="sheet_unk"
                        )
                else:
                    render_extension_section_block(
                        df_pos_source, c_ext, c_rh, c_vel, is_right_hand,
                        symbol_map_dict, category_orders_dict, month_color_map, key_prefix="chart"
                    )
                    
                # --- ⚾️ 回転イメージ（Rapsodo回転データ参照） ---
                st.divider()
                st.subheader(f"⚾️ 回転イメージ（{spin_label}回転データ参照）")
                if {'Pitch Type', c_dir, c_rev} <= set(df_rot_source.columns):
                    valid_df = df_rot_source.dropna(subset=['Pitch Type', c_dir, c_rev])
                else:
                    valid_df = pd.DataFrame()
                
                if not valid_df.empty:
                    render_spin_image(valid_df, c_dir, c_rev, c_eff, is_right_hand)
                else:
                    st.info("ℹ️ この条件に該当する回転データがありません。")

# --- 左メニュー(☰)構造 ---
is_admin = st.session_state.get("is_admin", False)
menu_items = ["🏠 ホーム", "📊 分析フィードバック", "⚖️ 比較分析"]
if is_admin:
    menu_items.append("📥 投手データ登録・削除")

with st.sidebar:
    st.markdown("### ⚾ 投球解析システム")
    st.caption("管理者ログイン中" if is_admin else "ログイン中")
    page = st.radio("メニュー", menu_items, key="nav_page", disabled=st.session_state['is_uploading'])

    p_name = None
    if page == "📊 分析フィードバック":
        nav_df = visible_df()
        tracked = set(nav_df['Player Name'].dropna().unique()) if 'Player Name' in nav_df.columns else set()
        if tracked or game_pitchers():
            st.divider()
            names = tracked | set(game_pitchers())
            if st.session_state.get("pitch_view_p") and not is_hidden(st.session_state["pitch_view_p"]):
                names.add(st.session_state["pitch_view_p"])
            names = sorted(names)
            if "pitch_view_p" not in st.session_state and my_player() in names:
                st.session_state["pitch_view_p"] = my_player()
            p_name = st.selectbox("分析する選手", names, key="pitch_view_p")

    st.divider()
    if st.button("ログアウト", use_container_width=True, disabled=st.session_state['is_uploading']):
        st.session_state.clear()
        st.rerun()

if page != "🏠 ホーム":
    st.session_state.pop("featured_players", None)  # ホームに戻るたびに選び直す

if page == "🏠 ホーム":
    render_home_page()

elif page == "⚖️ 比較分析":
    render_compare_page()

# ==========================================
# 投手データ登録・削除（管理者のみ）
# ==========================================
elif page == "📥 投手データ登録・削除" and is_admin:
    st.header("📝 投手データ管理（登録・削除）")
    
    if st.session_state['is_uploading']:
        st.warning("⏳ **【現在：登録処理中（ロック中）】** データをGitHubへ一括保存しています。完了するまで他の操作や次の選手の選択はできません。")
    else:
        st.success("🟢 **【現在：登録可能】** 次の選手やファイルの選択が可能です。「一括登録する」ボタンを押してデータを登録してください。")

    op_mode = st.radio(
        "行う操作を選択してください",
        ["📥 新規データの追加登録", "🗑️ 登録済みデータの選択削除", "🏟️ 試合データの登録・削除"],
        horizontal=True,
        key="pitch_manage_op_mode",
        disabled=st.session_state['is_uploading']
    )
    
    st.divider()

    if op_mode == "📥 新規データの追加登録":
        st.subheader("📥 投球データの複数ファイル一括アップロード")
        
        col_reg1, col_reg2 = st.columns(2)
        with col_reg1:
            target_player = st.selectbox(
                "対象の選手を選択", 
                sorted(VISIBLE_PLAYERS), 
                key="pitch_reg_p",
                disabled=st.session_state['is_uploading']
            )
        with col_reg2:
            data_type = st.radio(
                "練習種別（試合区別）", 
                ["ブルペン", "シートBT"], 
                horizontal=True, 
                key="pitch_reg_type",
                disabled=st.session_state['is_uploading']
            )
        
        st.info("📌 計測機器はファイル名で判別します。ファイル名に「トラックマン」か「ラプソード」を入れてください。（例: 26.12.23_トラックマン.csv）")
        
        uploaded_files = st.file_uploader(
            "投球データファイルを複数選択してアップロード (.csv / .xlsx)", 
            type=['csv', 'xlsx', 'xls'], 
            accept_multiple_files=True, 
            key="pitch_file_uploader",
            disabled=st.session_state['is_uploading']
        )
        
        if uploaded_files:
            st.info(f"📁 選択されたファイル数: {len(uploaded_files)}件（ファイル名から日付を自動判別します）")
            
            preview_data = []
            for f in uploaded_files:
                parsed_date = extract_date_from_filename(f.name)
                preview_data.append({"ファイル名": f.name, "自動判別された日付": parsed_date, "計測機器": detect_device(f.name) or "❌ 判別できません"})
            st.dataframe(pd.DataFrame(preview_data), use_container_width=True)
            unknown = [f.name for f in uploaded_files if detect_device(f.name) is None]
            if unknown:
                st.error("ファイル名に「トラックマン」か「ラプソード」のどちらか一方を入れてから選び直してください: " + "、".join(unknown))
            
            if st.button("🚀 投球データを一括登録する", key="btn_save_pitch", disabled=st.session_state['is_uploading'] or bool(unknown), type="primary", use_container_width=True):
                st.session_state['is_uploading'] = True
                st.rerun()

        if st.session_state['is_uploading'] and uploaded_files:
            progress_bar = st.progress(0)
            status_text = st.empty()
            
            try:
                total_files = len(uploaded_files)
                latest_db = load_data_from_github(GITHUB_PITCH_FILE_PATH)
                updated_db = latest_db.copy() if not latest_db.empty else pd.DataFrame()
                
                success_count = 0
                new_frames = []
                replace_keys = set()
                for idx, uploaded_file in enumerate(uploaded_files):
                    file_name = uploaded_file.name
                    target_date_str = extract_date_from_filename(file_name)
                    data_source = detect_device(file_name)
                    if data_source is None:
                        raise ValueError(f"計測機器を判別できません: {file_name}")
                    status_text.text(f"⏳ 処理中 ({idx+1}/{total_files}): {file_name} (日付: {target_date_str}) を処理しています...")
                    
                    file_ext = os.path.splitext(file_name)[-1].lower()
                    if file_ext == '.csv':
                        bytes_data = uploaded_file.getvalue()
                        try:
                            text_data = bytes_data.decode('utf-8')
                        except UnicodeDecodeError:
                            text_data = bytes_data.decode('shift-jis', errors='ignore')
                            
                        lines = text_data.splitlines()
                        skip = 0
                        for line_idx, line in enumerate(lines):
                            if ('"No"' in line) or ('"Pitch Type"' in line) or ('PitchNo' in line):
                                skip = line_idx
                                break
                                
                        new_df = pd.read_csv(io.StringIO(text_data), skiprows=skip)
                    else:
                        temp_df = pd.read_excel(uploaded_file, nrows=15, header=None)
                        skip = 0
                        for line_idx, row in temp_df.iterrows():
                            row_str = str(row.values)
                            if 'No' in row_str or 'PitchType' in row_str or 'PitchNo' in row_str:
                                skip = line_idx
                                break
                        uploaded_file.seek(0)
                        new_df = pd.read_excel(uploaded_file, skiprows=skip)
                        
                    new_df = new_df.rename(columns=COLUMN_MAP)
                    new_df['Player Name'] = target_player
                    new_df['Date'] = target_date_str
                    new_df['Data Type'] = data_type
                    new_df['Data Source'] = data_source
                    
                    new_df = standardize_pitch_types(new_df)
                    new_df = ensure_batter_side_column(new_df)
                    
                    cols_to_num = ['Spin Rate', 'Spin Efficiency', 'VB', 'HB', 'Velocity', 'RelHeight', 'RelSide', 'Extension', 'VertRelAngle']
                    for c in cols_to_num:
                        if c in new_df.columns:
                            new_df[c] = pd.to_numeric(new_df[c].astype(str).str.replace('%', ''), errors='coerce')
                    
                    new_frames.append(new_df)
                    replace_keys.add((target_date_str, "Rapsodo" in data_source))
                        
                    success_count += 1
                    progress_bar.progress((idx + 1) / total_files)
                
                # 同じ選手・日付・種別・計測機器の登録済みデータだけを差し替える
                if not updated_db.empty and all(col in updated_db.columns for col in ['Player Name', 'Date', 'Data Type']):
                    sources = updated_db['Data Source'] if 'Data Source' in updated_db.columns else pd.Series("", index=updated_db.index)
                    keys = zip(updated_db['Date'].astype(str).str[:10], sources.astype(str).str.contains("Rapsodo"))
                    same = pd.Series([k in replace_keys for k in keys], index=updated_db.index)
                    updated_db = updated_db[~(same & (updated_db['Player Name'] == target_player) & (updated_db['Data Type'] == data_type))]
                updated_db = pd.concat([updated_db] + new_frames, ignore_index=True)
                
                status_text.text("💾 GitHubへデータを同期保存中...")
                success, message = save_to_github_direct(updated_db, GITHUB_PITCH_FILE_PATH, f"Batch add pitch data for {target_player}")
                
                if success:
                    st.success(f"🎉 すべてのファイル ({success_count}件) の登録が正常に完了しました！次の選手を選択できるようになりました。")
                    st.balloons()
                else:
                    st.error(f"❌ GitHubへの保存に失敗しました: {message}")
                    
            except Exception as e:
                st.error(f"❌ 処理中にエラーが発生しました: {e}")
            finally:
                st.session_state['is_uploading'] = False
                time.sleep(1.5)
                st.rerun()
    elif op_mode == "🏟️ 試合データの登録・削除":
        render_game_admin()
    else:
        st.subheader("🗑️ 登録済みデータの選択・完全削除")
        
        db_df = load_data_from_github(GITHUB_PITCH_FILE_PATH)
        db_df = standardize_pitch_types(db_df)
        
        if db_df.empty:
            st.warning("現在、データベースに登録済みのデータが見つかりません。")
        else:
            db_df['Date'] = db_df['Date'].astype(str)
            if 'Data Source' not in db_df.columns:
                db_df['Data Source'] = "標準"
            else:
                db_df['Data Source'] = db_df['Data Source'].fillna("標準")
                
            registered_players = sorted(n for n in db_df['Player Name'].dropna().unique().tolist() if not is_hidden(n))
            
            del_selected_player = st.selectbox("1. 削除対象の選手を選択してください", registered_players, key="del_p_select")
            player_records = db_df[db_df['Player Name'] == del_selected_player]
            
            group_keys = ['Date', 'Data Type', 'Data Source']
            sessions = player_records.groupby(group_keys).size().reset_index(name='投球数')
            
            if sessions.empty:
                st.info(f"ℹ️ {del_selected_player} の登録データはありません。")
            else:
                session_options = []
                for idx, r in sessions.iterrows():
                    session_options.append(f"{r['Date']} | {r['Data Type']} | {r['Data Source']} ({r['投球数']}球)")
                
                del_selected_session = st.selectbox("2. 削除するデータ項目を選択してください", session_options, key="del_s_select")
                
                sel_idx = session_options.index(del_selected_session)
                target_session = sessions.iloc[sel_idx]
                
                s_date = target_session['Date']
                s_type = target_session['Data Type']
                s_source = target_session['Data Source']
                
                delete_target_mask = (
                    (db_df['Player Name'] == del_selected_player) & 
                    (db_df['Date'] == s_date) & 
                    (db_df['Data Type'] == s_type) & 
                    (db_df['Data Source'] == s_source)
                )
                
                target_df = db_df[delete_target_mask]
                
                st.markdown("---")
                st.subheader("🎯 削除の細かさを指定")
                
                del_scope = st.radio(
                    "削除の範囲を選択してください",
                    ["選択したセッションの全データを一括削除", "指定した球種のみ削除", "特定の球を複数選んで削除 (複数選択可)"],
                    key="del_scope_option"
                )
                
                final_delete_mask = delete_target_mask.copy()
                
                if del_scope == "選択したセッションの全データを一括削除":
                    st.error(f"🚨 **削除内容確認**: 【{del_selected_player}】 の **{s_date} ({s_type} / {s_source})** 全 {len(target_df)} 件を削除します。")
                
                elif del_scope == "指定した球種のみ削除":
                    if 'Pitch Type' in target_df.columns:
                        avail_types = sort_pitch_types(target_df['Pitch Type'].dropna().unique().tolist())
                        sel_pt = st.selectbox("削除したい球種を選択", avail_types, key="del_pt_select")
                        
                        final_delete_mask = delete_target_mask & (db_df['Pitch Type'] == sel_pt)
                        del_cnt = len(db_df[final_delete_mask])
                        st.error(f"🚨 **削除内容確認**: 【{del_selected_player}】 の **{s_date} ({s_type})** から **球種: {sel_pt}** ({del_cnt}件) を削除します。")
                    else:
                        st.warning("球種データが見つからないため一括削除を行います。")
                elif del_scope == "特定の球を複数選んで削除 (複数選択可)":
                    preview_df = target_df.reset_index()
                    
                    row_options = preview_df['index'].tolist()
                    def format_row(row_idx):
                        r = preview_df[preview_df['index'] == row_idx].iloc[0]
                        pt = r['Pitch Type'] if 'Pitch Type' in r and pd.notna(r['Pitch Type']) else '不明'
                        vel = f"{r['Velocity']} km/h" if 'Velocity' in r and pd.notna(r['Velocity']) else ''
                        return f"ID:{row_idx} - 球種:{pt} {vel}"
                    selected_row_indices = st.multiselect(
                        "削除したい球（1球または複数球）を選択してください",
                        options=row_options,
                        format_func=format_row,
                        key="del_rows_multiselect"
                    )
                    
                    if selected_row_indices:
                        final_delete_mask = db_df.index.isin(selected_row_indices)
                        st.error(f"🚨 **削除内容確認**: 選択された {len(selected_row_indices)} 件の投球データを削除します。")
                    else:
                        final_delete_mask = pd.Series(False, index=db_df.index)
                        st.info("💡 上記の選択ボックスから削除したい球を選択してください。")
                st.markdown("---")
                st.write("▼ 削除対象となるデータのプレビュー")
                st.dataframe(db_df[final_delete_mask][['Player Name', 'Date', 'Data Type', 'Pitch Type', 'Velocity']].head(10), use_container_width=True)
                
                confirm_check = st.checkbox("上記データを削除することを確認しました", key="del_final_check")
                
                if st.button("🚨 このデータを完全に削除する", key="btn_execute_delete", disabled=(not confirm_check or not final_delete_mask.any()), type="primary", use_container_width=True):
                    with st.spinner("GitHub上のデータベースから削除を実行中..."):
                        try:
                            cleaned_db = db_df[~final_delete_mask]
                            success, msg = save_to_github_direct(cleaned_db, GITHUB_PITCH_FILE_PATH, f"Delete pitch data: {del_selected_player}")
                            
                            if success:
                                st.success("🎉 データの削除が正常に完了しました！")
                                time.sleep(1)
                                st.rerun()
                            else:
                                st.error(f"❌ 削除データの失敗: {msg}")
                        except Exception as ex:
                            st.error(f"❌ 削除処理エラー: {ex}")

# ==========================================
# 分析フィードバック
# ==========================================
elif page == "📊 分析フィードバック":
    st.markdown(f'<div class="page-banner">📊 投球解析フィードバック ｜ {html.escape(str(p_name or ""))}</div>', unsafe_allow_html=True)
    tab_track, tab_game = st.tabs(["📈 トラッキングデータ", "🏟️ 試合詳細成績"])
    with tab_track:
        render_tracking_analysis(p_name)
    with tab_game:
        render_game_detail(p_name)
