; Instalador do Lakesis - compile com o Inno Setup 6.3 ou superior (ISCC.exe)
#define MyAppName "Lakesis - Cortador de Vídeos"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Phelipe Ribeiro | Solução Institucional sem fins Lucrativos"
#define MyAppExe "Lakesis.exe"

[Setup]
AppId={{B6F1E3A2-7C4D-4E58-9A21-5D3C8F0A7E19}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppComments=Desenvolvido por Phelipe Ribeiro | Solução Institucional sem fins Lucrativos. Proibida a venda e comercialização.
AppCopyright=© 2026 Phelipe Ribeiro. Proibida a venda e comercialização.
DefaultDirName={autopf}\Lakesis
DefaultGroupName=Lakesis
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#MyAppExe}
SetupIconFile=icone.ico
OutputDir=installer_output
OutputBaseFilename=Lakesis_Setup_{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Instala sem exigir administrador (útil em estações institucionais); o usuário pode escolher "para todos".
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=licenses\LICENSE_LAKESIS.txt
InfoBeforeFile=licenses\THIRD_PARTY_NOTICES.txt
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=Instalador do Lakesis - Cortador de Vídeos
VersionInfoCopyright=© 2026 Phelipe Ribeiro. Desenvolvido por Phelipe Ribeiro | Solução Institucional sem fins Lucrativos. Proibida a venda e comercialização.
VersionInfoProductName={#MyAppName}

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"; GroupDescription: "Atalhos:"

[Files]
Source: "dist\Lakesis\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "licenses\*"; DestDir: "{app}\licenses"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Lakesis"; Filename: "{app}\{#MyAppExe}"
Name: "{autoprograms}\Lakesis - Licenças e avisos"; Filename: "{app}\licenses"
Name: "{autodesktop}\Lakesis"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Abrir o Lakesis agora"; Flags: nowait postinstall skipifsilent
