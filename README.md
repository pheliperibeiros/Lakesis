# Lakesis — Cortador de Vídeos

Aplicativo desktop (Windows) que divide vídeos para respeitar limites de tamanho (ex.: 70 MB)
ou de duração, com sobreposição de contexto entre as partes (padrão: 5 s). Pensado para o
envio de mídia em sistemas institucionais como o e-Proc (Poder Judiciário).

- **Motor de vídeo:** FFmpeg (build GPL com libx264, para o modo "Corte Preciso")
- **Interface:** CustomTkinter
- **Saída:** sempre `.mp4` com `faststart`

## Principais garantias

- Cada parte é conferida contra o limite; excedentes são sinalizadas no sumário e no aviso final.
- No modo "Corte Preciso", o bitrate é limitado (CRF + maxrate) para caber no limite.
- Falhas aparecem no sumário e na mensagem final.
- O cancelamento interrompe o FFmpeg na hora e apaga o arquivo parcial.

## Executar a partir do código

```powershell
pip install customtkinter
python cortador_videos.py
```

O FFmpeg precisa estar no `PATH` ou em `vendor\bin\ffmpeg.exe` (o `build.ps1` baixa esse binário).

## Gerar o instalador

Requisitos: Python 3, [Inno Setup 6.3+](https://jrsoftware.org/isinfo.php) e conexão com a internet
na primeira execução (download do FFmpeg GPL).

```powershell
.\build.ps1
```

O script cria o ambiente `.venv-build`, baixa o FFmpeg para `vendor\bin`, roda o PyInstaller
(`lakesis.spec`) e compila o instalador com o Inno Setup (`installer.iss`).
O resultado fica em `installer_output\Lakesis_Setup_<versão>.exe`.

## Estrutura

| Arquivo | Descrição |
| --- | --- |
| `cortador_videos.py` | Código da aplicação (interface + divisão via FFmpeg) |
| `lakesis.spec` | Configuração do PyInstaller |
| `installer.iss` | Script do instalador (Inno Setup) |
| `version_info.txt` | Metadados de versão do executável |
| `icone.ico` | Ícone do app e do instalador |
| `build.ps1` | Build completo (venv → FFmpeg → PyInstaller → instalador) |
| `licenses/` | Licença do Lakesis e avisos/licenças de terceiros (FFmpeg GPLv3) |

## Licença

Desenvolvido por Phelipe Ribeiro — solução institucional sem fins lucrativos.
Proibida a venda e comercialização. Consulte `licenses/LICENSE_LAKESIS.txt` e
`licenses/THIRD_PARTY_NOTICES.txt`.
