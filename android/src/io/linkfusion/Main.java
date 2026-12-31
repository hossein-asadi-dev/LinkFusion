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
    private CheckBox direct;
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
    public void onCreate(Bundle b){
        super.onCreate(b);
        ScrollView root=new ScrollView(this);root.setBackgroundColor(INK);
        layout=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(dp(24),dp(48),dp(24),dp(46));root.addView(layout);setContentView(root);
        text("LinkFusion",32,Color.WHITE,10).setTypeface(Typeface.DEFAULT_BOLD);
        direct=new CheckBox(this);
        direct.setTextColor(SKY);
        direct.setChecked(getPreferences(0).getBoolean("direct",false));
        direct.setOnCheckedChangeListener((v,on)->getPreferences(0).edit().putBoolean("direct",on).apply());
        layout.addView(direct);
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
        gaming.setChecked(getPreferences(0).getBoolean("game",false));
        gaming.setOnCheckedChangeListener((v,on)->getPreferences(0).edit().putBoolean("game",on).apply());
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
        new Thread(() -> {
            try {Vault.prepare(this);initialized=true;}
            catch(Exception e){runOnUiThread(() -> status.setText("Device keystore unavailable"));}
        }).start();
    }
    private void connect(){startForegroundService(new Intent(this,FusionService.class)
        .putExtra("direct",direct.isChecked()).putExtra("game",gaming.isChecked()));}
    protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(request==7 && result==RESULT_OK) connect();
    }
    private final Runnable render=new Runnable(){
        public void run(){
            direct.setEnabled(!FusionService.running);
            direct.setText(direct.isChecked()?"Direct Joker · Blue bypassed":"Direct Joker off · Joker → Blue");
            boolean has=initialized && new File(getFilesDir(),direct.isChecked()?"joker.enc":"joker-blue.enc").isFile();
            action.setEnabled(has || FusionService.running);
            gaming.setEnabled(!FusionService.running);
            action.setText(FusionService.running?"Disconnect":"Connect both links");
            if(initialized) status.setText(has?FusionService.status:"Waiting for selected profile");
            wifi.setText(FusionService.wifiStats);mobile.setText(FusionService.mobileStats);
            timer.postDelayed(this,600);
        }
    };
    public void onResume(){super.onResume();render.run();}
    public void onPause(){timer.removeCallbacks(render);super.onPause();}
}
