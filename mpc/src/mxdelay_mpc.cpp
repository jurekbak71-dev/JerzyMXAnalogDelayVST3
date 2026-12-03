#include "mpc_plugin.h"
#include "../../source/mxdelay_dsp.h"
#include <array>
#include <cmath>
#include <string>
#include <vector>

using namespace JerzyAudio;

class MXDelayMPC final : public mpc::Plugin {
    MXDelayParams p;
    MXDelayDSP<float> dsp;
    std::vector<double*> targets; // populated only during construction; stable member addresses
    double bpm = 120.0;
    static mpc::PluginInfo description() {
        mpc::PluginInfo i;
        i.name="MX Analog Delay MPC"; i.vendor="Jerzy Audio";
        i.uniqueId=MPC_FOURCC('J','M','X','D'); i.version=1000;
        i.numInputs=2; i.numOutputs=2; i.isInstrument=false;
        return i;
    }
    void bind(double& v, mpc::Param q) {
        addParam(q); targets.push_back(&v);
    }
    void pct(double& v,const std::string& id,const std::string& name) {
        bind(v,mpc::floatParam(id.c_str(),name.c_str(),0,100,float(v*100),"%",1));
    }
    void sw(double& v,const std::string& id,const std::string& name) {
        bind(v,mpc::boolParam(id.c_str(),name.c_str(),v>=.5));
    }
    void choice(double& v,const std::string& id,const std::string& name,std::vector<std::string> values) {
        const int initial=normIndex(v,int(values.size()));
        bind(v,mpc::choiceParam(id.c_str(),name.c_str(),std::move(values),initial));
    }
    void pan(double& v,const std::string& id,const std::string& name) {
        bind(v,mpc::floatParam(id.c_str(),name.c_str(),-100,100,float(v*200-100),"%",1));
    }
public:
    MXDelayMPC():mpc::Plugin(description()) {
        pct(p.mix,"mix","Mix");
        bind(p.inputTrim,mpc::floatParam("input_trim","Input Trim",-18,18,0,"dB",1));
        bind(p.outputTrim,mpc::floatParam("output_trim","Output Trim",-18,12,-3,"dB",1));
        choice(p.routing,"routing","Routing",{"Series","Parallel","Split L/R"});
        sw(p.bypass,"bypass","Bypass"); sw(p.spill,"spill","Spillover");
        choice(p.machineCondition,"condition","Condition",{"Serviced","Used","Worn","Damaged"});
        static const char* names[]={"MultiHead Reel","Tape Echo","Oil Can","Tube Echo","BBD","Doubletrack","Dual Digital","Space Echo 202","BBD Machine 101"};
        static const char* shortNames[]={"Reel","Tape","Oil","Tube","BBD","Double","Digital","Space","101"};
        static const char* controls[kAlgorithmCount][14]={
          {"Mechanics","Wear","Spacing","Low Cut","Head Spread","Saturation","Play Head 1","Play Head 2","Play Head 3","Play Head 4","Feedback Head 1","Feedback Head 2","Feedback Head 3","Feedback Head 4"},
          {"Tape Age","Wow","Flutter","Crinkle","Bias","Low Contour","Spring","Machine Mode"},
          {"Disc Wear","Viscosity","Static","Head Mix","Tone","Drift"},
          {"Mechanics","Tape Age","Bias","Tube Preamp","Record Level","Stereo Spread"},
          {"Voice","Filter","Mod Depth","Mod Rate","Companding","BBD Noise"},
          {"Saturation","Wobble","Blend","Blend Type","Stereo Width","Auto-Flange"},
          {"Converter","Delay 2 Ratio","Mod Depth","Cross Feedback","Repeat Dynamics","Tone"},
          {"Saturation","Wow Flutter","Tape Age","Bass","Treble","Reverb","Head Spread","Twist","Head 1","Head 2","Head 3","Head 4"},
          {"Mode","Variation","Mod Depth","Mod Rate","Tone","Stereo","Companding","BBD Grit"}
        };
        for(int s=0;s<2;++s) {
            auto& x=p.slot[s]; const std::string id=s==0?"a_":"b_", n=s==0?"A ":"B ";
            choice(x.algorithm,id+"algorithm",n+"Model",std::vector<std::string>(names,names+kAlgorithmCount));
            sw(x.enable,id+"enable",n+"Enable"); sw(x.sync,id+"sync",n+"Sync");
            choice(x.division,id+"division",n+"Division",{"1/1","1/2.","1/2","1/4.","1/4","1/8.","1/8","1/4T","1/16","1/8T"});
            bind(x.time,mpc::logParam((id+"time").c_str(),(n+"Time").c_str(),1,2500,float(freeTimeMs(x.time)),"ms",1));
            pct(x.feedback,id+"feedback",n+"Feedback"); pct(x.level,id+"level",n+"Level");
            pan(x.pan,id+"pan",n+"Pan"); pct(x.duck,id+"duck",n+"Duck");
            for(int h=0;h<4;++h) pan(x.headPan[h],id+"head_pan_"+std::to_string(h+1),n+"Head "+std::to_string(h+1)+" Pan");
            for(int a=0;a<kAlgorithmCount;++a) for(int k=0;k<14&&controls[a][k];++k) {
                auto& v=x.c[a][k];
                const std::string key=id+"model_"+std::to_string(a)+"_"+std::to_string(k);
                const std::string label=n+shortNames[a]+" "+controls[a][k];
                if(a==4&&k==0) choice(v,key,label,{"3205","3005","Multi"});
                else if(a==1&&k==7) choice(v,key,label,{"Fixed","Multi","Single"});
                else if(a==5&&k==3) choice(v,key,label,{"Sum","Invert","Bounce"});
                else if(a==6&&k==0) choice(v,key,label,{"24/96","ADM","12 bit"});
                else if(a==8&&k==0) choice(v,key,label,{"Classic","Vintage","Modern","Multi-head","Non-linear","Ambience","Reflect","Doubling+Delay","Wide","Dual Mod","Pan","Pattern"});
                else if((a==0&&k>=6&&k<=13)||(a==7&&k>=8&&k<=11)) sw(v,key,label);
                else pct(v,key,label);
            }
        }
        for(int f=0;f<4;++f) {
            auto& x=p.fx[f]; const std::string id="fx"+std::to_string(f+1)+"_",n="FX"+std::to_string(f+1)+" ";
            choice(x.type,id+"type",n+"Type",{"Off","Chorus","Flanger","LoFi","Overdrive","Granular"});
            pct(x.amount,id+"amount",n+"Amount"); pct(x.rate,id+"rate",n+"Rate");
            pct(x.depth,id+"depth",n+"Depth"); pct(x.drive,id+"drive",n+"Drive");
            choice(x.route,id+"route",n+"Route",{"Input/Pre","Wet Only"});
        }
    }
    void prepare(double sr,int) override { dsp.prepare(sr,2); }
    void reset() override { dsp.reset(); bpm=120.0; }
    void process(mpc::ProcessContext& ctx) override {
        for(int i=0;i<numParams();++i) {
            const float v=getNormalised(i);
            if(std::isfinite(v)) *targets[size_t(i)]=std::clamp(double(v),0.0,1.0);
        }
        if(ctx.transport.tempoValid&&std::isfinite(ctx.transport.bpm)&&ctx.transport.bpm>1.0)
            bpm=ctx.transport.bpm;
        if(ctx.numFrames<=0||ctx.numOutputs<=0||!ctx.outputs) return;
        // The original DSP reads, but never writes, its input buffers.
        float* in[2]={ctx.inputs&&ctx.numInputs>0?const_cast<float*>(ctx.inputs[0]):nullptr,
                      ctx.inputs&&ctx.numInputs>1?const_cast<float*>(ctx.inputs[1]):nullptr};
        float* out[2]={ctx.outputs[0],ctx.numOutputs>1?ctx.outputs[1]:nullptr};
        double peak=0;
        dsp.process(in,out,std::min(2,ctx.numOutputs),ctx.numFrames,p,bpm,peak);
    }
};
MPC_PLUGIN_ENTRY(MXDelayMPC)
