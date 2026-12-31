$ErrorActionPreference="Stop"
New-Item -ItemType Directory -Force "$PSScriptRoot/build" | Out-Null
Push-Location "$PSScriptRoot/.."
try {
$u=Split-Path (Split-Path (Split-Path (Get-Command adb).Source));
$env:JAVA_HOME="$u\OpenJDK";
$env:Path="$env:JAVA_HOME\bin;$env:Path";
$sdk="$u\SDK";
$ndk="$u\NDK";
Set-Location android;
$ndk=cmd /c "for %I in (`"$ndk`") do @echo %~sI";
$env:TEMP=$env:TMP=(Resolve-Path build).Path;

function Get-Source($name,$url,$rev) {
    $dir="build/$name"
    if(!(Test-Path "$dir/.git")){
        Run-Tool git init $dir
        Run-Tool git -C $dir remote add origin $url
        Run-Tool git -C $dir fetch --depth 1 origin $rev
        Run-Tool git -C $dir checkout --detach $rev
    }
    if((git -C $dir rev-parse HEAD) -ne $rev){throw "Unexpected $name revision"}
    Run-Tool git -C $dir submodule update --init --recursive --depth 1
}
function Get-Jar($name,$path,$sha){
    $file="build/$name.jar"
    if(!(Test-Path $file)){Run-Tool curl.exe -fsSL "https://repo.maven.apache.org/maven2/$path" -o $file}
    if((Get-FileHash $file).Hash -ne $sha){throw "Invalid $file"}
}
function Run-Tool($exe) { & $exe @args; if($LASTEXITCODE){throw "$exe failed"} }
Get-Source hev https://github.com/heiher/hev-socks5-tunnel.git 7e0a318bb157b25f660fdf5477b8e89a13097065
Get-Source kcp https://github.com/skywind3000/kcp.git b1a7a2101dcbb96017681a500d6b82bbe5a88766
Get-Jar jsch com/github/mwiede/jsch/0.2.24/jsch-0.2.24.jar A5A1780B951E7F0E746E95617EA73C082C495AE6179912196F00A28DAEA101FD
Get-Jar bc org/bouncycastle/bcprov-jdk18on/1.80/bcprov-jdk18on-1.80.jar E8AD209F8C58D291A37CA9750E9E9FAC60596956C983E49DD8282381DD8B3249
& "$ndk\ndk-build.cmd" NDK_PROJECT_PATH=. APP_BUILD_SCRIPT=native/Android.mk APP_ABI=arm64-v8a APP_PLATFORM=android-28 NDK_OUT=build/obj NDK_LIBS_OUT=build/lib APP_MODULES="hev-socks5-tunnel lf-kcp" -j6 *> build/ndk.log;Get-Content build/ndk.log -Tail 14
if($LASTEXITCODE){throw "NDK failed"}
New-Item -ItemType Directory -Force build/assets/licenses | Out-Null
foreach($p in 'kcp','hev','hev/src/core','hev/third-part/hev-task-system','hev/third-part/lwip','hev/third-part/yaml'){
    Copy-Item "build/$p/LICENSE" ("build/assets/licenses/"+$p.Replace('/','-')+".txt")
}
$bt="$sdk\build-tools\34.0.0"
$api="$sdk\platforms\android-36\android.jar"

New-Item -ItemType Directory -Force build/gen,build/classes,build/dex|Out-Null
Run-Tool "$bt/aapt2.exe" compile --dir res -o build/res.zip
Run-Tool "$bt/aapt2.exe" link -I $api --manifest AndroidManifest.xml --java build/gen -o build/unsigned.apk build/res.zip
$src=(Get-ChildItem src,build/gen -Recurse -Filter *.java).FullName
Run-Tool javac -parameters -encoding UTF-8 --release 8 -classpath "$api;build/jsch.jar;build/bc.jar" -d build/classes @src
Run-Tool jar cf build/classes.jar -C build/classes .
Run-Tool java -cp "C:\Program Files\Android\Android Studio\plugins\android\lib\r8.jar" com.android.tools.r8.D8 --min-api 35 --lib $api --output build/dex build/classes.jar build/jsch.jar build/bc.jar
Run-Tool jar uf build/unsigned.apk -C build/dex . -C build lib -C build assets
Run-Tool "$bt/zipalign.exe" -f 4 build/unsigned.apk build/aligned.apk
if(!(Test-Path build/debug.jks)){Run-Tool keytool -genkeypair -alias androiddebugkey -keystore build/debug.jks -storepass android -keypass android -keyalg RSA -keysize 2048 -validity 3650 -dname "CN=LinkFusion Local Development"}
Run-Tool "$bt/apksigner.bat" sign --ks build/debug.jks --ks-pass pass:android --out build/LinkFusion.apk build/aligned.apk
Run-Tool "$bt/apksigner.bat" verify --verbose build/LinkFusion.apk
} finally {Pop-Location}
