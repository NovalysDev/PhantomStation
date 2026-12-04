
uint32_t sh4_rte_count,sh4_rte_pc,sh4_rte_sp;
void (*sh4_on_exception)(SH4CPU *cpu);
static int irq=3,rounds;
int sh4_irq_depth(void){return irq;}
void sh4_set_irq_depth(int value){irq=value;}
static uint32_t vectors;
uint32_t sh4_irq_vectors(void){return vectors;}
void sh4_set_irq_vectors(uint32_t mask){vectors=mask;}
int sh4_api_return_pending(void){return 0;}
void (*sh4_native_unwind_hook)(uintptr_t frame);
int sh4_wince_threads(void){return 0;}
void dcrecomp_dump_calltrace(int n){(void)n;}
void func_8C001000(SH4CPU *cpu);
void func_8C002000(SH4CPU *cpu);
static void restore_target(SH4CPU *cpu,int target){
    cpu->r[15]=target==1?0x8c030000:0x8c040000;
    cpu->pr=target==1?0x8c001234:0x8c002234;
    cpu->pc=0x8c009000;
    cpu->r[7]=0x12340000u+(unsigned)target;
    phantom_stack_switched(cpu,0x8c060000,0x8c007777,1);
    exit(41);
}

/* BEGIN_TRANSLATED_BODY */

void func_8C001000(SH4CPU *cpu) {
    volatile unsigned long long live_value=0x1122334455667788ULL;
    cpu->r[4]=0x8c050000;cpu->r[15]=0x8c030000;cpu->pr=0x8c001234;
    if(phantom_ctx_save(phantom_setjmp_slot(cpu))){
        if(live_value!=0x1122334455667788ULL || irq!=3 || cpu->r[7]!=0x12340001u)exit(42);
        ++rounds;
        if(rounds==1){
            /* Returning nonlocally to A has left B's activation. */
            if(!g_resume[1].native_expired || g_resume[0].native_expired)exit(43);
        }
        if(rounds==600){
            printf("{\"rounds\":%d,\"fibers\":%d,\"owner_a\":%d,\"owner_b\":%d,\"irq\":%d,\"live_value\":%llu}\n",
                rounds,g_count,g_resume[0].owner,g_resume[1].owner,irq,live_value);
            exit(g_count==2 && g_resume[0].owner==0 && g_resume[1].owner==1?0:44);
        }
        restore_target(cpu,2);
        return;
    }
    func_8C002000(cpu);
    cpu->r[0]+=1; /* A must remain a caller while B saves its own point. */
}
void func_8C002000(SH4CPU *cpu) {
    cpu->r[4]=0x8c050000; /* Reuse scratch buffer with different guest SP/PC. */
    cpu->r[15]=0x8c040000;cpu->pr=0x8c002234;
    if(phantom_ctx_save(phantom_setjmp_slot(cpu)))exit(45);
    restore_target(cpu,1);
}

/* END_TRANSLATED_BODY */

void sh4_call_indirect(SH4CPU *cpu){
    if(cpu->pc!=0x8c002234 || cpu->r[7]!=0x12340002u)exit(46);
    restore_target(cpu,1);
}
int main(void){
    SH4CPU cpu={0};if(!fibers_ready(&cpu))return 47;
    phantom_threads_enable();func_8C001000(&cpu);return 48;
}
