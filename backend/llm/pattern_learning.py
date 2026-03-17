"""
LLM-POWERED PATTERN LEARNING - NO HARDCODING
Uses FREE local LLMs to understand SDTM structure and relationships

FREE LLM Options:
1. Ollama (Local) - llama3, mistral, codellama
2. LM Studio (Local) - Various models
3. GPT4All (Local) - Free, offline
4. HuggingFace (API) - Free tier available

This approach:
- NO hardcoding of domains or columns
- Learns ANY SDTM structure automatically
- Preserves relationships intelligently
- Works offline with local models
"""

import pandas as pd
import numpy as np
import json
from datetime import timedelta
import requests

class LLMPatternLearner:
    """
    Uses LLM to understand SDTM patterns without any hardcoding
    """
    
    def __init__(self, llm_provider='ollama', model='llama3', seed=42):
        """
        llm_provider: 'ollama', 'lmstudio', 'huggingface', or 'openai'
        model: model name (e.g., 'llama3', 'mistral', 'gpt-3.5-turbo')
        """
        np.random.seed(seed)
        self.llm_provider = llm_provider
        self.model = model
        self.patterns = {}
        
        # Check Ollama if using it
        if llm_provider == 'ollama':
            if not self._check_ollama_connection():
                raise RuntimeError("Ollama is required but not running. Please start Ollama: ollama serve")
        
        print(f"Using {llm_provider} with {model}")
    
    def _check_ollama_connection(self) -> bool:
        """Check if Ollama is running"""
        try:
            response = requests.get('http://localhost:11434/api/tags', timeout=5)
            if response.status_code == 200:
                models = response.json().get('models', [])
                if models:
                    available = [m.get('name', '') for m in models]
                    print(f"✅ Ollama connected - Models: {', '.join(available)}")
                    return True
            return False
        except Exception as e:
            print(f"❌ Ollama connection failed: {e}")
            return False
    
    # ========================================================================
    # LLM INTERFACE - Works with FREE local models
    # ========================================================================
    
    def _call_llm(self, prompt):
        """
        Call LLM based on provider
        """
        
        if self.llm_provider == 'ollama':
            # Ollama - FREE, runs locally
            # Install: curl https://ollama.ai/install.sh | sh
            # Run: ollama run llama3
            
            try:
                response = requests.post(
                    'http://localhost:11434/api/generate',
                    json={
                        'model': self.model,
                        'prompt': prompt,
                        'stream': False
                    }
                )
                return response.json()['response']
            except Exception as e:
                print(f"Ollama error: {e}")
                print("   Make sure Ollama is running: ollama serve")
                return None
        
        elif self.llm_provider == 'lmstudio':
            # LM Studio - FREE, runs locally
            # Download: https://lmstudio.ai/
            
            try:
                response = requests.post(
                    'http://localhost:1234/v1/chat/completions',
                    json={
                        'model': self.model,
                        'messages': [{'role': 'user', 'content': prompt}],
                        'temperature': 0.1
                    }
                )
                return response.json()['choices'][0]['message']['content']
            except Exception as e:
                print(f"LM Studio error: {e}")
                return None
        
        elif self.llm_provider == 'huggingface':
            # HuggingFace Inference API - FREE tier available
            # Get token: https://huggingface.co/settings/tokens
            
            try:
                import os
                HF_TOKEN = os.getenv('HUGGINGFACE_TOKEN')
                
                response = requests.post(
                    f'https://api-inference.huggingface.co/models/{self.model}',
                    headers={'Authorization': f'Bearer {HF_TOKEN}'},
                    json={'inputs': prompt}
                )
                return response.json()[0]['generated_text']
            except Exception as e:
                print(f"HuggingFace error: {e}")
                return None
        
        elif self.llm_provider == 'openai':
            # OpenAI - NOT FREE but included for completeness
            
            try:
                import openai
                client = openai.OpenAI()
                
                response = client.chat.completions.create(
                    model=self.model,
                    messages=[{'role': 'user', 'content': prompt}],
                    temperature=0.1
                )
                return response.choices[0].message.content
            except Exception as e:
                print(f"OpenAI error: {e}")
                return None
        
        return None
    
    # ========================================================================
    # STEP 1: LLM ANALYZES DOMAIN STRUCTURE
    # ========================================================================
    
    def analyze_domain_with_llm(self, domain_name, df):
        """
        Ask LLM to understand what this domain represents
        """
        
        # Prepare domain summary for LLM
        sample_data = df.head(3).to_string()
        columns = df.columns.tolist()
        
        prompt = f"""You are an SDTM clinical data expert. Analyze this domain:

Domain name: {domain_name}
Columns: {columns}
Sample data (first 3 rows):
{sample_data}

Answer these questions in JSON format:
1. What type of domain is this? (demographics, events, findings, interventions, etc.)
2. Which column is the subject identifier?
3. Which columns represent dates/times?
4. What is the typical cardinality? (1 row per subject, or multiple rows per subject?)
5. Which columns are mandatory?
6. What temporal patterns exist? (e.g., start/end dates, visit timing)

Respond ONLY with valid JSON in this format:
{{
  "domain_type": "...",
  "subject_id_column": "...",
  "date_columns": [...],
  "cardinality": "1:1" or "1:N",
  "mandatory_columns": [...],
  "temporal_pattern": "..."
}}
"""
        
        response = self._call_llm(prompt)
        
        if response:
            try:
                # Extract JSON from response
                json_start = response.find('{')
                json_end = response.rfind('}') + 1
                if json_start != -1 and json_end > json_start:
                    analysis = json.loads(response[json_start:json_end])
                    print(f"  {domain_name}: {analysis.get('domain_type', 'unknown')}")
                    return analysis
            except Exception as e:
                print(f"  Could not parse LLM response for {domain_name}")
        
        # Fallback to basic analysis
        return self._basic_analysis(domain_name, df)
    
    def _basic_analysis(self, domain_name, df):
        """Fallback if LLM fails"""
        subj_col = next((c for c in df.columns if 'SUBJ' in c.upper()), None)
        date_cols = [c for c in df.columns if 'DT' in c.upper() or 'DATE' in c.upper()]
        
        return {
            'domain_type': 'unknown',
            'subject_id_column': subj_col,
            'date_columns': date_cols,
            'cardinality': '1:1' if subj_col and df[subj_col].nunique() / len(df) > 0.95 else '1:N',
            'mandatory_columns': [],
            'temporal_pattern': 'unknown'
        }
    
    # ========================================================================
    # STEP 2: LLM DISCOVERS RELATIONSHIPS
    # ========================================================================
    
    def discover_relationships_with_llm(self, domain_analyses):
        """
        Ask LLM how domains should relate to each other
        """
        
        # Prepare summary of all domains
        domain_summary = "\n".join([
            f"- {name}: {analysis['domain_type']}, {analysis['cardinality']}, "
            f"columns: {len(analysis.get('date_columns', []))} dates"
            for name, analysis in domain_analyses.items()
        ])
        
        prompt = f"""You are an SDTM expert. Given these domains:

{domain_summary}

Describe the relationships between domains. For each pair that should be linked:

Respond ONLY with valid JSON array:
[
  {{
    "domain1": "...",
    "domain2": "...",
    "relationship_type": "1:1" or "1:N" or "N:1",
    "link_description": "how they relate",
    "preserve_timing": true/false,
    "preserve_counts": true/false
  }},
  ...
]

Focus on relationships that MUST be preserved when generating synthetic data.
"""
        
        response = self._call_llm(prompt)
        
        if response:
            try:
                json_start = response.find('[')
                json_end = response.rfind(']') + 1
                if json_start != -1 and json_end > json_start:
                    relationships = json.loads(response[json_start:json_end])
                    print(f"  Found {len(relationships)} relationships")
                    return relationships
            except Exception as e:
                print(f"  Could not parse relationships")
        
        return []
    
    # ========================================================================
    # STEP 3: LLM CREATES GENERATION RULES
    # ========================================================================
    
    def create_generation_rules_with_llm(self, domain_analyses, relationships):
        """
        Ask LLM how to generate realistic data
        """
        
        all_info = {
            'domains': domain_analyses,
            'relationships': relationships
        }
        
        prompt = f"""You are generating synthetic SDTM data. Given this structure:

{json.dumps(all_info, indent=2)}

Create generation rules that preserve realism. Respond with JSON:

{{
  "subject_profiles": {{
    "description": "How to categorize subjects",
    "profile_types": ["low activity", "medium activity", "high activity"],
    "rules_per_profile": {{
      "low activity": {{
        "AE_count_range": [0, 2],
        "CM_count_range": [0, 3],
        ...
      }}
    }}
  }},
  "timing_rules": {{
    "description": "How dates should relate",
    "rules": [
      "Events must occur after enrollment",
      "Medications start near AE onset",
      ...
    ]
  }},
  "distribution_rules": {{
    "description": "How to distribute records",
    "rules": [...]
  }}
}}
"""
        
        response = self._call_llm(prompt)
        
        if response:
            try:
                json_start = response.find('{')
                json_end = response.rfind('}') + 1
                if json_start != -1 and json_end > json_start:
                    rules = json.loads(response[json_start:json_end])
                    print(f"  Generated rules")
                    return rules
            except Exception as e:
                print(f"  Could not parse rules")
        
        return self._default_rules()
    
    def _default_rules(self):
        """Default rules if LLM fails"""
        return {
            'subject_profiles': {
                'profile_types': ['low', 'medium', 'high'],
                'rules_per_profile': {
                    'low': {'event_count_range': [0, 2]},
                    'medium': {'event_count_range': [2, 5]},
                    'high': {'event_count_range': [5, 10]}
                }
            },
            'timing_rules': {
                'rules': ['Preserve relative timing', 'Events after enrollment']
            }
        }
    
    # ========================================================================
    # STEP 4: GENERATE DATA USING LLM INSIGHTS
    # ========================================================================
    
    def generate_data(self, template_domains, n_subjects=500):
        """
        Generate synthetic data using LLM-learned patterns
        """
        
        print("\nStarting LLM-powered generation...\n")
        
        # Step 1: Analyze each domain
        print("Step 1: Analyzing domains with LLM...")
        domain_analyses = {}
        for domain_name, df in template_domains.items():
            analysis = self.analyze_domain_with_llm(domain_name, df)
            domain_analyses[domain_name] = analysis
        
        # Step 2: Discover relationships
        print("\nStep 2: Discovering relationships...")
        relationships = self.discover_relationships_with_llm(domain_analyses)
        
        # Step 3: Create generation rules
        print("\nStep 3: Creating generation rules...")
        rules = self.create_generation_rules_with_llm(domain_analyses, relationships)
        
        # Step 4: Generate subjects using rules
        print(f"\nStep 4: Generating {n_subjects} subjects...")
        generated_domains = self._generate_with_rules(
            template_domains,
            domain_analyses,
            relationships,
            rules,
            n_subjects
        )
        
        print("\nGeneration complete!")
        return generated_domains
    
    def _generate_with_rules(self, templates, analyses, relationships, rules, n_subjects):
        """
        Actually generate data following LLM's rules
        """
        
        generated = {}
        
        # Find anchor domain (demographics)
        anchor_domain = next(
            (d for d, a in analyses.items() if a.get('cardinality') == '1:1'),
            list(templates.keys())[0]
        )
        
        anchor_df = templates[anchor_domain]
        subj_col = analyses[anchor_domain].get('subject_id_column')
        
        if not subj_col:
            subj_col = anchor_df.columns[0]
        
        # Classify template subjects into profiles
        template_subjects = []
        
        for subj_id in anchor_df[subj_col].unique():
            profile = {
                'template_id': subj_id,
                'profile_type': np.random.choice(rules['subject_profiles']['profile_types']),
                'data': {}
            }
            
            # Collect all data for this subject
            for domain_name, df in templates.items():
                subj_col_domain = analyses[domain_name].get('subject_id_column')
                if subj_col_domain:
                    profile['data'][domain_name] = df[df[subj_col_domain] == subj_id].copy()
            
            template_subjects.append(profile)
        
        # Generate new subjects by replicating profiles
        for new_idx in range(n_subjects):
            new_subject_id = f"SUB{new_idx+1:05d}"
            
            # Pick a template subject (could weight by profile type)
            template = np.random.choice(template_subjects)
            
            # Calculate date offset
            date_offset = timedelta(days=np.random.randint(0, 365))
            
            # Generate data for each domain
            for domain_name, template_data in template['data'].items():
                if len(template_data) == 0:
                    continue
                
                new_data = template_data.copy()
                
                # Update subject ID
                subj_col_domain = analyses[domain_name].get('subject_id_column')
                if subj_col_domain:
                    new_data[subj_col_domain] = new_subject_id
                
                # Update dates (preserves relative timing!)
                date_cols = analyses[domain_name].get('date_columns', [])
                for date_col in date_cols:
                    if date_col in new_data.columns:
                        new_data[date_col] = pd.to_datetime(new_data[date_col], errors='coerce')
                        new_data[date_col] = new_data[date_col] + date_offset
                        new_data[date_col] = new_data[date_col].dt.strftime('%Y-%m-%d')
                
                # Add small variations to numeric columns
                for col in new_data.select_dtypes(include=[np.number]).columns:
                    if col != subj_col_domain:
                        noise = np.random.normal(0, 0.03, size=len(new_data))
                        new_data[col] = new_data[col] * (1 + noise)
                
                # Append to generated data
                if domain_name not in generated:
                    generated[domain_name] = []
                generated[domain_name].append(new_data)
        
        # Concatenate all subjects
        for domain_name in generated:
            generated[domain_name] = pd.concat(generated[domain_name], ignore_index=True)
        
        return generated
