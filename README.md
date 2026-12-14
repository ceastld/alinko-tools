# Alinko Tools

Alinko 的 Python 工具库。每项功能通过自己的子模块提供，首版提供 `alinko_tools.zepp`。需要 Python 3.11 或更新版本。

## 安装

```sh
python -m pip install alinko-tools
```

在项目中使用时，可将 `alinko-tools>=0.1.0` 加入 `pyproject.toml` 的 `dependencies`。发行文件也可从 GitHub 下载。[PyPI 项目](https://pypi.org/project/alinko-tools/) · [GitHub 发行版](https://github.com/ceastld/alinko-tools/releases)

## Zepp Life 步数

`submit_steps` 使用邮箱或中国大陆手机号登录，覆盖北京时间当天的步数总值。步数范围为 1 至 98,800。示例从 `ZEPP_ACCOUNT` 和 `ZEPP_PASSWORD` 环境变量读取凭据。

```python
import asyncio
import os

from alinko_tools.zepp import submit_steps


async def main():
    result = await submit_steps(os.environ["ZEPP_ACCOUNT"], os.environ["ZEPP_PASSWORD"], 1234)
    print(result.date, result.steps)


asyncio.run(main())
```

参数无效时抛出 `ValueError`，登录或提交失败时抛出 `ZeppError`。`ZeppSubmissionUnconfirmed` 是 `ZeppError` 的子类，表示 Zepp 可能已经处理请求。遇到此异常时，请先在 Zepp Life 核对步数再重试。

协议实现参考了 [ZeppStepTool](https://github.com/ceastld/ZeppStepTool) 网页版。

## 开发与发布

```sh
uv run --no-lock pytest
uv build
```

GitHub Actions 会测试并构建 wheel 和源码包。PyPI 发布需要在 [PyPI Publishing](https://pypi.org/manage/account/publishing/) 配置项目 `alinko-tools` 的 Trusted Publisher，仓库填 `ceastld/alinko-tools`，工作流填 `package.yml`，环境填 `pypi`。配置后，从 GitHub Actions 选择版本标签并手动运行 `Python package`。
