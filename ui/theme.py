"""UAIR Academic Assistant look, following Utica University branding: orange #E55200, gray #B5BCC5, Roboto Slab headings (colors/fonts taken from utica.edu).
Put the official logo at assets/utica-logo.svg (see README) and it is used automatically; otherwise a text wordmark is shown."""
import base64
from pathlib import Path
import streamlit as st

ORANGE, GRAY, INK = "#E55200", "#B5BCC5", "#1E1E1E"
LOGO = Path(__file__).parent / "assets" / "utica-logo.svg"

CSS = f"""
<style>
  [data-testid="stHeader"] {{ background: transparent; }}
  .block-container {{ padding-top: 4.6rem; }}
  .ut-bar {{ position: fixed; top: 0; left: 0; right: 0; z-index: 1000010; height: 58px; background: #fff;
            border-bottom: 4px solid {ORANGE}; display: flex; align-items: center; gap: 14px; padding: 0 28px; }}
  .ut-bar img {{ height: 34px; }}
  .ut-word {{ font-family: 'Roboto Slab', Georgia, serif; font-weight: 700; font-size: 20px; letter-spacing: .5px; color: {INK}; }}
  .ut-word b {{ color: {ORANGE}; }}
  .ut-app {{ font-size: 14px; color: #555; border-left: 1px solid {GRAY}; padding-left: 14px; }}
  .ut-right {{ margin-left: auto; font-size: 12.5px; color: #666; }}
  h1, h2, h3 {{ color: {INK}; }}
  h1 {{ border-bottom: 3px solid {ORANGE}; padding-bottom: .3rem; display: inline-block; }}
  [data-testid="stSidebar"] {{ background: #F4F5F7; border-right: 1px solid #E3E5E8; }}
  [data-testid="stSidebarContent"] {{ padding-top: 52px; }}
  [data-testid="stSidebarCollapseButton"], [data-testid="stExpandSidebarButton"] {{ margin-top: 58px; }}
  .ut-card {{ background: #fff; border: 1px solid #E3E5E8; border-top: 4px solid {ORANGE}; padding: 14px 16px; margin-bottom: 10px; }}
  .ut-card .name {{ font-family: 'Roboto Slab', Georgia, serif; font-size: 18px; font-weight: 700; }}
  .ut-card .meta {{ font-size: 13px; color: #555; line-height: 1.55; }}
  .ut-private {{ font-size: 12.5px; color: #444; background: #FFF4EC; border-left: 3px solid {ORANGE}; padding: 8px 10px; }}
  .ut-foot {{ font-size: 12px; color: #777; margin-top: 2rem; border-top: 1px solid #E3E5E8; padding-top: .6rem; }}
  .ut-login {{ max-width: 430px; }}
  .ut-prog-head {{ font-size: 13.5px; color: #333; margin: 2px 0 5px; }}
  .ut-prog-head b {{ color: {ORANGE}; font-size: 16px; }}
  .ut-prog {{ display: flex; width: 100%; border-radius: 999px; overflow: hidden; background: #D9DDE3; }}
  .ut-prog div {{ height: 100%; }}
  .ut-legend {{ display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; color: #555; margin: 6px 0 10px; }}
  .ut-legend i {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 5px; vertical-align: -1px; }}
  .ut-sub {{ font-weight: 600; font-size: 14px; margin: 14px 0 4px; }}
  .ut-chips {{ line-height: 2; }}
  .ut-chip {{ display: inline-block; padding: 1px 9px; margin: 0 4px 2px 0; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; }}
</style>
"""


APP_NAME = "UAIR Academic Assistant"


def apply(app_name=APP_NAME, right=""):
    st.markdown(CSS, unsafe_allow_html=True)
    if LOGO.exists():
        mark = f'<img src="data:image/svg+xml;base64,{base64.b64encode(LOGO.read_bytes()).decode()}" alt="Utica University">'
    else:
        mark = '<span class="ut-word">UTICA <b>UNIVERSITY</b></span>'
    st.markdown(f'<div class="ut-bar">{mark}<span class="ut-app">{app_name}</span><span class="ut-right">{right}</span></div>',
                unsafe_allow_html=True)


def footer():
    st.markdown(f'<div class="ut-foot">{APP_NAME} · Computer Science (B.S. and M.S.). Course, schedule, calendar and policy '
                'information comes from Utica University catalog sources. Confirm academic decisions with your adviser. '
                'Independent student project, not an official Utica University service.</div>', unsafe_allow_html=True)
