from __future__ import annotations
from pydantic import BaseModel, Field, field_validator, BeforeValidator
from typing import List, Dict, Any, Optional, Annotated
 
import asyncio
import datetime
import base64
import re
from typing import List
 
from curl_cffi.requests import AsyncSession  # 关键引入
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from bs4 import BeautifulSoup
from pydantic import TypeAdapter
 
from app.logger import LOG
# from app.models.schemas import Weather
# 1. 定义清洗函数
def clean_degree(v):
    if v is None:
        return None
    if isinstance(v, str):
        return int(v.replace("℃", "").replace("°C", "").strip())
    return v
 
# 2. 定义一个自定义类型：TempInt
# 它的意思是：先经过 clean_degree 处理，再转为 int
TempInt = Annotated[int, BeforeValidator(clean_degree)]
 
 
class Weather(BaseModel):
    """
    历史天气
    """
    htemp: TempInt = Field(..., description="平均高温")
    ltemp: TempInt = Field(..., description="平均低温")
    max_htemp: Optional[TempInt] = Field(None, description="极端高温")
    min_ltemp: Optional[TempInt] = Field(None, description="极端低温")
    weather: Optional[str] = Field(None, description="天气状况描述，如'晴'")
    dayOfMonth: Optional[List[Weather]] = Field(None, description="当月的每日天气列表")
 
# ================= 配置区域 =================
KEY = "5ha5Z7cZ3WNbD3rA"
IV = "AYk98XaiBwCi0Dst"
 
# ================= 加密逻辑 (保持同步即可，CPU密集型) =================
def aes_cbc_encrypt(data, key, iv):
    if isinstance(data, str): data = data.encode('utf-8')
    if isinstance(key, str): key = key.encode('utf-8')
    if isinstance(iv, str): iv = iv.encode('utf-8')
    cipher = AES.new(key, AES.MODE_CBC, iv)
    return base64.b64encode(cipher.encrypt(pad(data, AES.block_size))).decode('utf-8')
 
# ================= 异步爬虫逻辑 =================
async def fetch_weather(year: int, month: int):
    url_post = f"https://m.tianqi.com/lishi/monthdata/baohequ/{year}{month:0>2}"
    url_get = f"https://m.tianqi.com/lishi/baohequ/{year}{month:0>2}.html"
 
    # 1. 强制使用北京时间 (UTC+8)
    utc_now = datetime.datetime.now(datetime.UTC)
    beijing_now = utc_now.astimezone(datetime.timezone(datetime.timedelta(hours=8)))
    now_str = beijing_now.strftime('%Y%m%d%H%M%S')
 
    plaintext = f"baohequ_{now_str}"
    LOG.info(f"[-] 正在尝试明文: {plaintext}")
 
    encrypted_str = aes_cbc_encrypt(plaintext, KEY, IV)
 
    headers = {
        "Referer": f"https://m.tianqi.com/lishi/baohequ/{year}{month:0>2}.html",
    }
 
    # 【关键修改】使用 AsyncSession 上下文管理器
    # impersonate 参数在这里传入
    async with AsyncSession(impersonate="chrome136") as session:
        task_post = asyncio.create_task(
            session.post(
                url_post,
                headers=headers,
                data={"crypte": encrypted_str},
                timeout=10
            )
        )
        try:
            res_get = await session.get(
                url_get,
                headers=headers
            )
            res_get.raise_for_status()
        except Exception as e:
            # 如果主任务挂了，记得把后台的 POST 也清理掉，然后报错
            task_post.cancel()
            raise e
        soup = BeautifulSoup(res_get.text, "html.parser")
        htemp, ltemp, max_htemp, min_ltemp = soup.find("div", {"class": "count_temp"}).find_all(string=re.compile(r"(\d+)℃"))
        ret = Weather(htemp=htemp, ltemp=ltemp, max_htemp=max_htemp, min_ltemp=min_ltemp)
        try:
            res_post = await task_post
            res_post.raise_for_status()
            dayOfMonth = []
            for block in soup.find_all("a", {"class": "listto"}):
                h, l, w = map(lambda d: d.get_text(), block.find_all("div")[1: 4])
                dayOfMonth.append(Weather(htemp=h, ltemp=l, weather=w))
            adapter = TypeAdapter(List[Weather])
            dayOfMonth.extend(adapter.validate_python(res_post.json()))
            ret.dayOfMonth = dayOfMonth
        except Exception as e:
            LOG.error(e)
        return ret
 
 
# ================= 主函数 =================
async def main():
    try:
        # await 调用异步函数
        data = await fetch_weather(year=2025, month=11)
        print(data)
        print(len(data.dayOfMonth))
    except Exception as e:
        print(f"请求失败: {e}")
 
if __name__ == "__main__":
    # 运行异步事件循环
    asyncio.run(main())