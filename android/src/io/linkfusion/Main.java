package io.linkfusion;
import android.app.*;
import android.content.*;
import android.os.*;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.net.VpnService;
import android.view.*;
import android.widget.*;
import java.io.File;

public class Main extends Activity {
    private static final int MINT=0xff4fe2bf, SKY=0xff7bb7ff, INK=0xff091322, MUTED=0xffa4b7ce;
    private LinearLayout layout;
    private TextView status,wifi,mobile;
    private Button action;
    private CheckBox gaming;
    private Spinner profiles;
    private Button add,paste,copy;
    private String selected;
    private boolean supportsGaming;
    private byte[] envelope;
    private String pendingExport;
    private volatile boolean initialized;
    private final Handler timer=new Handler(Looper.getMainLooper());
    private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private GradientDrawable box(int color){
        GradientDrawable bg=new GradientDrawable();bg.setColor(color);bg.setCornerRadius(dp(18));return bg;
    }
    private TextView text(String msg,int size,int color,int margin){
        TextView t=new TextView(this); t.setText(msg);t.setTextColor(color);t.setTextSize(size);
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(margin);
        layout.addView(t,lp);return t;
    }
    private TextView card(String title,int color){
        text(title,15,color,24).setTypeface(Typeface.DEFAULT_BOLD);
        TextView v=text("—",16,Color.WHITE,8);v.setBackground(box(0xff15263c));
        v.setPadding(dp(18),dp(21),dp(18),dp(21));return v;
    }
    public void onCreate(Bundle saved){
        super.onCreate(saved);
        ScrollView root=new ScrollView(this);root.setBackgroundColor(INK);
        layout=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(dp(24),dp(48),dp(24),dp(46));root.addView(layout);setContentView(root);
        text("LinkFusion",32,Color.WHITE,10).setTypeface(Typeface.DEFAULT_BOLD);
        text("UDP PROFILE",13,SKY,12);
        profiles=new Spinner(this);
        layout.addView(profiles,-1,dp(52));
        add=new Button(this);
        LinearLayout tools=new LinearLayout(this);
        layout.addView(tools);
        paste=new Button(this);copy=new Button(this);
        add.setText("Import file");paste.setText("Paste");copy.setText("Copy / Save");
        for(Button b:new Button[]{add,paste,copy}){
            b.setAllCaps(false);
            tools.addView(b,new LinearLayout.LayoutParams(0,-2,1));
        }
        add.setOnClickListener(v -> pick(8));
        paste.setOnClickListener(v -> {
            ClipData clip=getSystemService(ClipboardManager.class).getPrimaryClip();
            CharSequence t=clip==null?null:clip.getItemAt(0).getText();
            if(t==null || t.length()>Portable.LIMIT){failed();return;}
            handle(t.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8),null);
        });
        copy.setOnClickListener(v -> copyLink(selected));
        status=text("Preparing device…",21,MINT,32);
        wifi=card("Wi-Fi",MINT);mobile=card("Mobile data",SKY);
        action=new Button(this);action.setBackground(box(MINT));action.setTextColor(INK);
        action.setAllCaps(false);action.setTextSize(17);
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,dp(58));lp.topMargin=dp(34);layout.addView(action,lp);
        text("Both links use data. This test VPN routes traffic from all apps. If it stops, Android can resume direct access.",14,MUTED,18);
        Button test=new Button(this);
        test.setText("Check VPN · 512 KB");
        layout.addView(test);
        gaming=new CheckBox(this);
        gaming.setText("Gaming Mode · duplicate UDP over both links");
        gaming.setTextColor(MINT);
        gaming.setOnCheckedChangeListener((v,on)->{
            if(selected!=null && initialized)getPreferences(0).edit().putBoolean("game."+selected,on).apply();
        });
        layout.addView(gaming);
        TextView result=text("",14,SKY,10);
        test.setOnClickListener(v -> {
            test.setEnabled(false);
            result.setText("Checking…");
            new Thread(() -> {
                String report=Check.run(getSystemService(android.net.ConnectivityManager.class));
                android.util.Log.i("LFStatus",report);
                runOnUiThread(() -> {result.setText(report);test.setEnabled(true);});
            }).start();
        });
        action.setOnClickListener(v -> {
            if(FusionService.running) {startService(new Intent(this,FusionService.class).setAction("stop"));return;}
            Intent consent=VpnService.prepare(this);
            if(consent!=null) startActivityForResult(consent,7);else connect();
        });
        profiles.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener(){
            public void onNothingSelected(AdapterView<?> v){}
            public void onItemSelected(AdapterView<?> v,View row,int pos,long id){
                String name=(String)v.getItemAtPosition(pos);
                if(!name.equals(selected))select(name);
            }
        });
        refresh(getPreferences(0).getString("profile",getPreferences(0).getBoolean("direct",false)?"joker":"joker-blue"));
    }
    private void refresh(String preferred){
        java.util.ArrayList<String> names=new java.util.ArrayList<>();
        for(File f:getFilesDir().listFiles()){
            String s=f.getName();
            if(s.endsWith(".enc") && Vault.valid(s.substring(0,s.length()-4)))names.add(s.substring(0,s.length()-4));
        }
        java.util.Collections.sort(names);
        profiles.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,names));
        if(names.isEmpty()){
            status.setText("Import a profile to connect");
            new Thread(()->{
                try{Vault.prepare(this);}
                catch(Exception e){runOnUiThread(()->status.setText("Device keystore unavailable"));}
            }).start();
            return;
        }
        int pos=Math.max(0,names.indexOf(preferred));
        profiles.setSelection(pos);
        select(names.get(pos));
    }
    private void select(String name){
        selected=name;initialized=false;supportsGaming=false;
        action.setEnabled(FusionService.running);gaming.setEnabled(false);
        status.setText("Opening profile…");
        new Thread(()->{
            try{
                boolean supported=Vault.load(this,name).getBoolean("gaming");
                runOnUiThread(()->{
                    if(!name.equals(selected))return;
                    supportsGaming=supported;
                    gaming.setText(supported?"Gaming Mode · duplicate UDP over both links":"Gaming unavailable for this profile");
                    gaming.setChecked(supported && getPreferences(0).getBoolean("game."+name,getPreferences(0).getBoolean("game",false)));
                    getPreferences(0).edit().putString("profile",name).apply();
                    initialized=true;
                });
            }catch(Exception e){runOnUiThread(()->{if(name.equals(selected))status.setText("Reimport this profile");});}
        }).start();
    }
    private void pick(int code){
        Toast.makeText(this,code==8?"Choose JSON or link file":"Choose matching .lfkey",Toast.LENGTH_LONG).show();
        startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"),code);
    }
    private void failed(){
        envelope=null;
        Toast.makeText(this,"Check the UDP profile, password or activation key",Toast.LENGTH_LONG).show();
    }
    private void copyLink(String name){
        new Thread(()->{
            try{
                org.json.JSONObject p=Vault.load(this,name);
                org.json.JSONObject w=p.optJSONObject("_envelope");
                if(w==null)w=new org.json.JSONObject().put("format",Portable.PLAIN).put("profile",p);
                String json=w.toString();
                String format=w.getString("format");
                String message=Portable.PLAIN.equals(format)?
                    "This config contains private credentials. Anyone with it can connect. Use only trusted devices and private storage.":
                    Portable.SPLIT.equals(format)?"The recipient also needs the matching activation key.":"The recipient also needs the password.";
                runOnUiThread(()->new AlertDialog.Builder(this).setTitle("Export "+name+"?")
                    .setMessage(message).setNegativeButton("Cancel",null)
                    .setNeutralButton("Save JSON",(d,b)->{
                        pendingExport=json;
                        startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT)
                            .addCategory(Intent.CATEGORY_OPENABLE).setType("application/json")
                            .putExtra(Intent.EXTRA_TITLE,name+".linkfusion.json"),10);
                    }).setPositiveButton("Copy link",(d,b)->{
                        String link;
                        try{link=Portable.link(json);}catch(java.io.IOException e){
                            Toast.makeText(this,"Too large for a link. Save JSON instead.",Toast.LENGTH_LONG).show();
                            return;
                        }
                        ClipData clip=ClipData.newPlainText("LinkFusion",link);
                        PersistableBundle extras=new PersistableBundle();
                        extras.putBoolean(ClipDescription.EXTRA_IS_SENSITIVE,true);
                        clip.getDescription().setExtras(extras);
                        getSystemService(ClipboardManager.class).setPrimaryClip(clip);
                    }).show());
            }catch(Exception e){runOnUiThread(this::failed);}
        }).start();
    }
    private void handleFile(int code,android.net.Uri uri){
        new Thread(()->{
            try{
                if(code==8)handle(Vault.read(this,uri,Portable.LIMIT),null);
                else handle(envelope,Vault.read(this,uri,1024));
            }catch(Exception e){runOnUiThread(this::failed);}
        }).start();
    }
    private void handle(byte[] config,byte[] secret){
        new Thread(()->{
            try{
                org.json.JSONObject wrapper=new org.json.JSONObject(Portable.json(config));
                String format=wrapper.getString("format");
                if(secret==null && Portable.SPLIT.equals(format)){
                    envelope=config;runOnUiThread(()->pick(9));
                    return;
                }
                if(secret==null && Portable.LOCKED.equals(format)){
                    runOnUiThread(()->{
                        EditText input=new EditText(this);
                        input.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
                        input.setSaveEnabled(false);
                        new AlertDialog.Builder(this).setTitle("Profile password").setView(input)
                            .setNegativeButton("Cancel",null).setPositiveButton("Open",(d,b)->{
                                handle(config,input.getText().toString().getBytes(java.nio.charset.StandardCharsets.UTF_8));
                                input.getText().clear();
                            }).show();
                    });
                    return;
                }
                org.json.JSONObject p=Vault.decode(wrapper,secret);
                envelope=null;
                String name=p.getString("name");
                boolean exists=new File(getFilesDir(),name+".enc").exists();
                runOnUiThread(()->new AlertDialog.Builder(this).setTitle((exists?"Replace ":"Import ")+name+"?")
                    .setMessage(p.optString("server")+" · UDP "+p.optInt("udp_port")+"\nGaming Mode "+(p.optBoolean("gaming")?"supported":"unavailable"))
                    .setNegativeButton("Cancel",null).setPositiveButton("Save",(dialog,which)->new Thread(()->{
                        try{Vault.save(this,p);runOnUiThread(()->refresh(name));}
                        catch(Exception e){runOnUiThread(this::failed);}
                    }).start()).show());
            }catch(Exception e){runOnUiThread(this::failed);}
            finally{if(secret!=null)java.util.Arrays.fill(secret,(byte)0);}
        }).start();
    }
    private void connect(){startForegroundService(new Intent(this,FusionService.class)
        .putExtra("profile",selected).putExtra("game",supportsGaming && gaming.isChecked()));}
    protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(request==7 && result==RESULT_OK) connect();
        if(request==10){
            String json=pendingExport;
            pendingExport=null;
            if(result==RESULT_OK && data!=null && json!=null)new Thread(()->{
                try(java.io.OutputStream out=getContentResolver().openOutputStream(data.getData(),"wt")){
                    out.write(json.getBytes(java.nio.charset.StandardCharsets.UTF_8));
                }catch(Exception e){
                    runOnUiThread(()->Toast.makeText(this,"Export failed",Toast.LENGTH_LONG).show());
                    return;
                }
                runOnUiThread(()->Toast.makeText(this,"Config saved",Toast.LENGTH_SHORT).show());
            }).start();
        }
        if(request==8 || request==9){
            if(result==RESULT_OK && data!=null)handleFile(request,data.getData());
            else envelope=null;
        }
    }
    private final Runnable render=new Runnable(){
        public void run(){
            profiles.setEnabled(!FusionService.running);
            add.setEnabled(!FusionService.running);
            paste.setEnabled(!FusionService.running);
            copy.setEnabled(initialized && !FusionService.running);
            action.setEnabled(initialized || FusionService.running);
            gaming.setEnabled(initialized && supportsGaming && !FusionService.running);
            action.setText(FusionService.running?"Disconnect":"Connect both links");
            if(initialized) status.setText(FusionService.status);
            wifi.setText(FusionService.wifiStats);mobile.setText(FusionService.mobileStats);
            timer.postDelayed(this,600);
        }
    };
    public void onResume(){super.onResume();render.run();}
    public void onPause(){timer.removeCallbacks(render);super.onPause();}
}
