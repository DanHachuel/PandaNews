export interface SecretInfo {
  configured: boolean;
  preview: string;
  // HOTFIX 0.6.10: flag explícita de "existe chave salva" — o botão Testar e
  // a listagem usam isto para actuar com o input vazio (chave mascarada).
  has_api_key?: boolean;
}

export interface Blog {
  id: number;
  nome: string;
  tema: string;
  regiao: string;
  fontes_rss: string[];
  estilo_editorial: string;
  frequencia_horas: number;
  status: string;
  // HOTFIX 0.6.11: conexão WordPress própria do blog (multi-blogs). A app
  // password NUNCA vem no GET — só as flags, para o placeholder mascarado.
  wordpress_url: string;
  wordpress_user: string;
  wordpress_category_id: number | null;
  wordpress_configurado: boolean;
  wordpress_password_configured: boolean;
  created_at: string;
}

export interface Noticia {
  id: number;
  blog_id: number;
  titulo: string;
  corpo: string;
  resumo: string;
  imagem_url: string;
  status: string;
  llm_provider: string;
  fonte_url?: string;
  fonte_titulo?: string;
  wordpress_post_id?: number | null;
  created_at: string;
}

export interface LogItem {
  id: number;
  blog_id: number | null;
  etapa: string;
  status: string;
  mensagem: string;
  created_at: string;
}

export interface Configuracoes {
  nvidia_api_key: SecretInfo;
  nvidia_base_url: string;
  nvidia_model: string;
  google_api_key: SecretInfo;
  google_base_url: string;
  google_model: string;
  llm_fallback_ordem: string;
  db_backend: string;
  supabase_url: string;
  supabase_service_role_key: SecretInfo;
  scheduler_ativo: boolean;
  intervalo_padrao_horas: number;
  meta_diaria: number;
  supabase_detectado: boolean;
  banco?: BancoStatus;
}

export interface Dashboard {
  blogs_total: number;
  blogs_ativos: number;
  noticias_total: number;
  noticias_hoje: number;
  noticias_pendentes: number;
  erros_total: number;
  scheduler_ativo: boolean;
  meta_diaria: number;
  faltam_meta: number;
  geracao_7dias: { data: string; total: number }[];
  ultimos_erros: LogItem[];
  onboarding: {
    llm_configurado: boolean;
    tem_blog: boolean;
    tem_noticia: boolean;
    concluidos: number;
  };
}

export interface ImagemItem {
  noticia_id: number;
  url: string;
  titulo: string;
  created_at: string;
}

export interface AutomacaoJob {
  blog_id: number;
  nome: string;
  frequencia_horas: number;
  proxima_execucao: string | null;
}

export interface AutomacaoStatus {
  ativo: boolean;
  jobs: AutomacaoJob[];
}

/** Estado do banco activo — 'SQLite local' ou 'Supabase conectado' (Fase 6). */
export interface BancoStatus {
  backend: 'sqlite' | 'supabase';
  rotulo: string;
  detectado: boolean;
  migrado: boolean;
  detalhe: string;
  backups: { nome: string; tamanho_bytes: number; criado_em: string }[];
}
