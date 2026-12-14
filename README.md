# OpenColinkTools

用于审计和发布 OpenColink 配套 Tools 的工作区。本仓库只托管经过确认的发布资源，
不承接各工具的功能开发。

## Resources

- [PlanList](src/PlanList/)

## Setup

```powershell
uv sync --python 3.12.12
```

## Run

各资源按其独立 README 启动。PlanList 的使用方式见
[src/PlanList/README.md](src/PlanList/README.md)。

## Check

```powershell
uv sync --check
```

## 文档

- [工程文档](doc/)
- [架构记忆](doc/arch/)
- [短期性能与工作记录](doc/perf/)
